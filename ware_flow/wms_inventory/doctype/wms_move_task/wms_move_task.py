# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WMSMoveTask(Document):
	def validate(self):
		if flt(self.qty) <= 0:
			frappe.throw(_("The quantity must be more than 0."))
		if self.from_location == self.to_location:
			frappe.throw(_("Choose two different locations."))
		for field in ("from_location", "to_location"):
			loc = frappe.db.get_value("WMS Location", self.get(field), ["warehouse", "status"], as_dict=True)
			if not loc or loc.warehouse != self.warehouse:
				frappe.throw(_("{0} is not a location of {1}.").format(self.get(field), self.warehouse))
			if field == "to_location" and loc.status == "Blocked" and self.status in ("Open", "In Progress"):
				frappe.throw(_("{0} is blocked.").format(self.to_location))
		if self.is_new() and not self.created_by_system:
			there = frappe.db.sql(
				"""select coalesce(sum(qty - reserved_qty), 0) from `tabWMS Location Stock`
				where location = %s and item_code = %s and ifnull(batch_no, '') = %s""",
				(self.from_location, self.item_code, self.batch_no or ""),
			)[0][0]
			if flt(there) + 1e-9 < flt(self.qty):
				frappe.throw(
					_("Only {0} of {1} can be moved from {2}.").format(
						flt(there), self.item_code, self.from_location
					)
				)

	def on_trash(self):
		if self.status == "Done":
			frappe.throw(_("A finished move is part of the stock history and can't be deleted."))
