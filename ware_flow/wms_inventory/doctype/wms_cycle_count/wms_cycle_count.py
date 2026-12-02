# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from ware_flow.utils.guard import keep_system_values

SYSTEM_FIELDS = (
	"status",
	"warehouse",
	"count_type",
	"blind_count",
	"accuracy",
	"total_lines",
	"counted_lines",
	"variance_lines",
	"variance_qty",
	"variance_value",
	"absolute_variance_value",
	"started_on",
	"counted_on",
	"approved_by",
	"approved_on",
	"stock_reconciliation",
	"exception",
)


class WMSCycleCount(Document):
	def validate(self):
		before = self.get_doc_before_save()
		if before and before.status != "Draft":
			keep_system_values(self, ("lines",), SYSTEM_FIELDS)
			return
		if self.status != "Draft":
			return
		if not frappe.db.exists("WMS Warehouse", self.warehouse):
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.warehouse))
		required = {"Zone": "zone", "Item": "item_code", "Velocity Class": "velocity_class"}.get(
			self.count_type
		)
		if required and not self.get(required):
			frappe.throw(_("Choose the {0} to count.").format(_(self.meta.get_label(required))))
		if self.zone and frappe.db.get_value("WMS Zone", self.zone, "warehouse") != self.warehouse:
			frappe.throw(_("Zone {0} is in another warehouse.").format(self.zone))
		for line in self.lines:
			if (
				line.location
				and frappe.db.get_value("WMS Location", line.location, "warehouse") != self.warehouse
			):
				frappe.throw(
					_("Row {0}: {1} is not a location of {2}.").format(
						line.idx, line.location, self.warehouse
					)
				)
		if not self.lines and self.count_type not in ("Locations", "Exception"):
			from ware_flow.utils.counting import lines_for, target_locations

			locations = target_locations(
				self.warehouse, self.count_type, self.zone, self.item_code, self.velocity_class
			)
			if not locations:
				frappe.throw(_("Nothing matches: no locations to count."))
			for row in lines_for(locations):
				self.append("lines", row)
		if not self.lines:
			frappe.throw(_("Add the locations to count."))
		self.total_lines = len(self.lines)

	def on_trash(self):
		if self.status not in ("Draft", "Cancelled"):
			frappe.throw(_("Cancel the count first: its locations are frozen."))
