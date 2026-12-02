# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, now_datetime, validate_email_address

from ware_flow.utils.calculations import minutes_between
from ware_flow.utils.notify import publish

INACTIVE = ("Completed", "No Show", "Cancelled")
COLORS = {
	"Scheduled": "#4dabf7",
	"Arrived": "#fab005",
	"In Progress": "#fd7e14",
	"Completed": "#40c057",
	"No Show": "#868e96",
	"Cancelled": "#ced4da",
}
NEXT = {
	"Scheduled": ("Arrived", "No Show", "Cancelled"),
	"Arrived": ("In Progress", "Completed", "Cancelled"),
	"In Progress": ("Completed",),
}
LATE_AFTER_MINUTES = 30


class WMSDockAppointment(Document):
	def validate(self):
		if not frappe.db.exists("WMS Warehouse", self.warehouse):
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.warehouse))
		if not self.scheduled_end and self.scheduled_start:
			self.scheduled_end = add_to_date(self.scheduled_start, hours=1)
		if get_datetime(self.scheduled_end) <= get_datetime(self.scheduled_start):
			frappe.throw(_("The slot must end after it starts."))
		if self.dock_door:
			loc = frappe.db.get_value(
				"WMS Location", self.dock_door, ["warehouse", "location_type"], as_dict=True
			)
			if not loc or loc.warehouse != self.warehouse:
				frappe.throw(_("{0} is not a location of {1}.").format(self.dock_door, self.warehouse))
			if loc.location_type not in ("Dock Door", "Receiving", "Staging"):
				frappe.throw(_("{0} is not a dock door or receiving area.").format(self.dock_door))
		if self.party and not self.party_type:
			frappe.throw(_("Choose whether the party is a supplier or a customer."))
		self.party_name = None
		if self.party_type and self.party:
			field = "supplier_name" if self.party_type == "Supplier" else "customer_name"
			self.party_name = frappe.db.get_value(self.party_type, self.party, field)
		if self.contact_email:
			validate_email_address(self.contact_email.strip(), throw=True)
			self.contact_email = self.contact_email.strip()
		self.check_clash()
		who = self.party_name or self.carrier or self.vehicle_no or _("Unnamed")
		self.title = f"{_(self.direction)}: {who}"
		self.color = COLORS.get(self.status, "#4dabf7")

	def check_clash(self):
		if not self.dock_door or self.status in INACTIVE:
			return
		other = frappe.get_all(
			"WMS Dock Appointment",
			filters={
				"dock_door": self.dock_door,
				"name": ("!=", self.name),
				"status": ("not in", INACTIVE),
				"scheduled_start": ("<", self.scheduled_end),
				"scheduled_end": (">", self.scheduled_start),
			},
			fields=["name", "title", "scheduled_start", "scheduled_end"],
			limit=1,
		)
		if other:
			o = other[0]
			frappe.throw(
				_("{0} is booked from {1} to {2} ({3}).").format(
					self.dock_door,
					frappe.utils.format_datetime(o.scheduled_start),
					frappe.utils.format_datetime(o.scheduled_end),
					o.title or o.name,
				),
				title=_("Dock Door Taken"),
			)

	def after_insert(self):
		from ware_flow.utils import emails

		emails.dock_appointment(self)

	def on_update(self):
		publish("dock", self.warehouse)

	def update_status(self, status: str) -> dict:
		if status not in NEXT.get(self.status, ()):
			frappe.throw(
				_("A {0} appointment can't become {1}.").format(_(self.status).lower(), _(status).lower())
			)
		now = now_datetime()
		if status == "Arrived":
			self.arrived_at = now
			self.late_minutes = max(minutes_between(get_datetime(self.scheduled_start), now), 0)
		elif status == "In Progress":
			self.started_at = now
		elif status == "Completed":
			self.arrived_at = self.arrived_at or now
			self.started_at = self.started_at or self.arrived_at
			self.completed_at = now
		self.status = status
		self.save()
		if status == "Arrived" and (self.late_minutes or 0) > LATE_AFTER_MINUTES:
			from ware_flow.utils.issues import raise_issue

			raise_issue(
				"Late Arrival",
				self.warehouse,
				location=self.dock_door,
				reference=(self.doctype, self.name),
				notify=False,
				description=_("{0} arrived {1} minutes after the slot started.").format(
					self.title, self.late_minutes
				),
			)
		return {"status": self.status, "late_minutes": self.late_minutes}
