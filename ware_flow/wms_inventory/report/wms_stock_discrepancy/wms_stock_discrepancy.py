# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.permissions import require_warehouse_access
from ware_flow.utils.reports import require_filters
from ware_flow.utils.settings import wms_warehouse

EPS = 1e-6


def execute(filters=None):
	"""WareFlow's location totals against ERPNext's warehouse balance, item by item."""
	filters = frappe._dict(filters or {})
	require_filters(filters, "warehouse")
	require_warehouse_access(filters.warehouse)
	wh = wms_warehouse(filters.warehouse, active_only=False) or frappe._dict()
	theirs = {
		r.item_code: r
		for r in frappe.db.sql(
			"""select b.item_code, b.actual_qty, b.valuation_rate, i.item_name, i.stock_uom
			from `tabBin` b join `tabItem` i on i.name = b.item_code
			where b.warehouse = %s and i.is_stock_item = 1""",
			filters.warehouse,
			as_dict=True,
		)
	}
	ours: dict = {}
	for r in frappe.db.sql(
		"""select s.item_code, s.location, sum(s.qty) as qty from `tabWMS Location Stock` s
		where s.warehouse = %s group by s.item_code, s.location""",
		filters.warehouse,
		as_dict=True,
	):
		entry = ours.setdefault(r.item_code, {"qty": 0.0, "unlocated": 0.0, "receiving": 0.0, "locations": 0})
		entry["qty"] += flt(r.qty)
		entry["locations"] += 1 if flt(r.qty) else 0
		if r.location == wh.get("default_location"):
			entry["unlocated"] += flt(r.qty)
		if r.location == wh.get("receiving_location"):
			entry["receiving"] += flt(r.qty)
	rows = []
	for item_code in sorted(set(theirs) | set(ours)):
		bin_row = theirs.get(item_code) or frappe._dict()
		mine = ours.get(item_code) or {"qty": 0.0, "unlocated": 0.0, "receiving": 0.0, "locations": 0}
		erp_qty = flt(bin_row.actual_qty)
		diff = round(mine["qty"] - erp_qty, 6)
		if abs(erp_qty) <= EPS and abs(mine["qty"]) <= EPS:
			continue
		if filters.differences_only and abs(diff) <= EPS:
			continue
		rows.append(
			{
				"item_code": item_code,
				"item_name": bin_row.item_name or frappe.get_cached_value("Item", item_code, "item_name"),
				"stock_uom": bin_row.stock_uom,
				"erpnext_qty": erp_qty,
				"wareflow_qty": mine["qty"],
				"difference": diff,
				"difference_value": diff * flt(bin_row.valuation_rate),
				"locations": mine["locations"],
				"unlocated_qty": mine["unlocated"],
				"receiving_qty": mine["receiving"],
				"status": _("Match") if abs(diff) <= EPS else _("Difference"),
			}
		)
	differences = [r for r in rows if abs(r["difference"]) > EPS]
	summary = [
		{"label": _("Items compared"), "value": len(rows), "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Items with a difference"),
			"value": len(differences),
			"datatype": "Int",
			"indicator": "red" if differences else "green",
		},
		{
			"label": _("Value of differences"),
			"value": sum(abs(r["difference_value"]) for r in differences),
			"datatype": "Currency",
			"indicator": "red" if differences else "green",
		},
		{
			"label": _("Still at the dock"),
			"value": sum(r["receiving_qty"] for r in rows),
			"datatype": "Float",
			"indicator": "orange",
		},
		{
			"label": _("Unlocated"),
			"value": sum(r["unlocated_qty"] for r in rows),
			"datatype": "Float",
			"indicator": "orange",
		},
	]
	return columns(), rows, None, None, summary


def columns():
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 140},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "erpnext_qty", "label": _("ERPNext Qty"), "fieldtype": "Float", "width": 110},
		{"fieldname": "wareflow_qty", "label": _("In Locations"), "fieldtype": "Float", "width": 110},
		{"fieldname": "difference", "label": _("Difference"), "fieldtype": "Float", "width": 100},
		{
			"fieldname": "difference_value",
			"label": _("Difference Value"),
			"fieldtype": "Currency",
			"width": 130,
		},
		{"fieldname": "locations", "label": _("Locations"), "fieldtype": "Int", "width": 85},
		{"fieldname": "receiving_qty", "label": _("At the Dock"), "fieldtype": "Float", "width": 100},
		{"fieldname": "unlocated_qty", "label": _("Unlocated"), "fieldtype": "Float", "width": 95},
		{"fieldname": "stock_uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 70},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
	]
