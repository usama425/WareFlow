# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from ware_flow.utils.settings import clear_cache

PERCENTS = (
	"max_fill_percent",
	"weight_tolerance_percent",
	"count_tolerance_percent",
	"abc_a_percent",
	"abc_b_percent",
)
POSITIVE = (
	"max_orders_per_wave",
	"max_lines_per_wave",
	"locations_per_count",
	"count_a_days",
	"count_b_days",
	"count_c_days",
	"velocity_days",
	"task_overdue_hours",
	"scan_log_days",
)


class WareFlowSettings(Document):
	def validate(self):
		for field in PERCENTS:
			if not 0 <= flt(self.get(field)) <= 100:
				frappe.throw(_("{0} must be between 0 and 100.").format(_(self.meta.get_label(field))))
		for field in POSITIVE:
			if cint(self.get(field)) < 0:
				frappe.throw(_("{0} can't be negative.").format(_(self.meta.get_label(field))))
		if flt(self.count_tolerance_value) < 0:
			frappe.throw(_("The count tolerance value can't be negative."))
		if flt(self.abc_b_percent) and flt(self.abc_b_percent) < flt(self.abc_a_percent):
			frappe.throw(_("Class B must cover at least as many picks as class A."))
		if (
			cint(self.count_a_days)
			and cint(self.count_b_days)
			and cint(self.count_b_days) < cint(self.count_a_days)
		):
			frappe.msgprint(
				_("Fast movers (A) are usually counted more often than B items."),
				indicator="orange",
				alert=True,
			)
		if self.default_warehouse and not frappe.db.exists("WMS Warehouse", self.default_warehouse):
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.default_warehouse))

	def on_update(self):
		clear_cache()
