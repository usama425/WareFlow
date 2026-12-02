# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from ware_flow.utils.notify import publish

CLOSED = ("Resolved", "Dismissed")


class WMSException(Document):
	def validate(self):
		self.reported_by = self.reported_by or frappe.session.user
		self.reported_on = self.reported_on or now_datetime()
		if (
			self.location
			and frappe.db.get_value("WMS Location", self.location, "warehouse") != self.warehouse
		):
			frappe.throw(_("{0} is not a location of {1}.").format(self.location, self.warehouse))
		if self.status == "Dismissed" and not self.resolution:
			self.resolution = "No Action Needed"
		if self.status == "Resolved" and not self.resolution:
			frappe.throw(_("Choose how the exception was resolved."))
		if self.status in CLOSED:
			if not self.resolved_on or self.has_value_changed("status"):
				self.resolved_by = frappe.session.user
				self.resolved_on = now_datetime()
		else:
			self.resolved_by = None
			self.resolved_on = None

	def on_update(self):
		publish("exception", self.warehouse)

	def start_count(self) -> str:
		"""Count the exception's location now."""
		if not self.location:
			frappe.throw(_("The exception has no location to count."))
		if self.cycle_count and frappe.db.get_value("WMS Cycle Count", self.cycle_count, "status") not in (
			"Posted",
			"Cancelled",
		):
			return self.cycle_count
		from ware_flow.utils import counting

		name = counting.create(self.warehouse, "Exception", locations=[self.location], exception=self.name)
		self.db_set({"cycle_count": name, "status": "In Progress"})
		return name

	def quarantine(self, qty: float | None = None) -> str:
		"""A move task that takes the goods to the warehouse's quarantine location."""
		from ware_flow.utils import replenishment
		from ware_flow.utils.settings import wms_warehouse

		wh = wms_warehouse(self.warehouse)
		if not (wh and wh.quarantine_location):
			frappe.throw(_("{0} has no quarantine location.").format(self.warehouse))
		if not (self.location and self.item_code):
			frappe.throw(_("The exception needs a location and an item to quarantine."))
		qty = qty or self.qty
		if not qty:
			frappe.throw(_("How many should go to quarantine?"))
		name = replenishment.create_move(
			self.warehouse,
			self.item_code,
			qty,
			self.location,
			wh.quarantine_location,
			batch_no=self.batch_no,
			task_type="Quarantine",
			reason=self.description,
			exception=self.name,
			priority="High",
		)
		self.db_set({"move_task": name, "status": "In Progress"})
		return name
