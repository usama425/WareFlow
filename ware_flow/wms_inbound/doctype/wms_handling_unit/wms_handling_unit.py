# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WMSHandlingUnit(Document):
	def validate(self):
		if (
			self.current_location
			and self.warehouse
			and frappe.db.get_value("WMS Location", self.current_location, "warehouse") != self.warehouse
		):
			frappe.throw(_("{0} is not a location of {1}.").format(self.current_location, self.warehouse))
		for row in self.items:
			if flt(row.qty) <= 0:
				frappe.throw(_("Row {0}: the quantity must be more than 0.").format(row.idx))
		if self.status != "Closed":
			self.status = "In Use" if self.items else "Empty"
		if not self.items:
			self.sales_order = None
			self.wave = None
		elif not self.sales_order:
			orders = {row.sales_order for row in self.items if row.sales_order}
			self.sales_order = orders.pop() if len(orders) == 1 else None
		if flt(self.gross_weight) < 0:
			frappe.throw(_("The weight can't be negative."))

	def on_trash(self):
		if self.items:
			frappe.throw(_("Empty {0} before deleting it.").format(self.name))
