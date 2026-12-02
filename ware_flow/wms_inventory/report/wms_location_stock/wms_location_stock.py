# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from ware_flow.utils.reports import conditions


def execute(filters=None):
	filters = frappe._dict(filters or {})
	where, values = conditions(
		filters,
		{
			"warehouse": "s.warehouse",
			"zone": "s.zone",
			"location_type": "l.location_type",
			"location": "s.location like",
			"item_code": "s.item_code",
			"batch_no": "s.batch_no",
		},
		"s.warehouse",
	)
	if filters.item_group:
		where += " and item.item_group = %(item_group)s"
		values["item_group"] = filters.item_group
	if filters.reserved_only:
		where += " and s.reserved_qty > 0"
	rows = frappe.db.sql(
		f"""select s.location, l.location_type, s.zone, s.item_code, s.item_name, item.item_group, s.batch_no,
			s.expiry_date, s.qty, s.reserved_qty, s.qty - s.reserved_qty as available_qty, item.stock_uom,
			coalesce(bin.valuation_rate, 0) as valuation_rate, s.first_in_on, s.last_movement_on,
			l.fill_percent, l.status as location_status, s.warehouse
		from `tabWMS Location Stock` s
		join `tabWMS Location` l on l.name = s.location
		left join `tabItem` item on item.name = s.item_code
		left join `tabBin` bin on bin.item_code = s.item_code and bin.warehouse = s.warehouse
		where s.qty != 0{where}
		order by s.warehouse, l.pick_sequence, s.location, s.item_code, s.expiry_date""",
		values,
		as_dict=True,
	)
	today = getdate(nowdate())
	for r in rows:
		r.value = flt(r.qty) * flt(r.valuation_rate)
		r.days_left = (getdate(r.expiry_date) - today).days if r.expiry_date else None
	return columns(), rows, None, None, summary(rows)


def columns():
	return [
		{
			"fieldname": "location",
			"label": _("Location"),
			"fieldtype": "Link",
			"options": "WMS Location",
			"width": 140,
		},
		{"fieldname": "location_type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "zone", "label": _("Zone"), "fieldtype": "Link", "options": "WMS Zone", "width": 100},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 170},
		{"fieldname": "batch_no", "label": _("Batch"), "fieldtype": "Link", "options": "Batch", "width": 120},
		{"fieldname": "expiry_date", "label": _("Expiry"), "fieldtype": "Date", "width": 95},
		{"fieldname": "days_left", "label": _("Days Left"), "fieldtype": "Int", "width": 80},
		{"fieldname": "qty", "label": _("Qty"), "fieldtype": "Float", "width": 80},
		{"fieldname": "reserved_qty", "label": _("Reserved"), "fieldtype": "Float", "width": 85},
		{"fieldname": "available_qty", "label": _("Available"), "fieldtype": "Float", "width": 85},
		{"fieldname": "stock_uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 70},
		{"fieldname": "value", "label": _("Value"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "fill_percent", "label": _("Location Full %"), "fieldtype": "Percent", "width": 110},
		{"fieldname": "location_status", "label": _("Location Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "first_in_on", "label": _("Stored Since"), "fieldtype": "Datetime", "width": 150},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 150,
		},
	]


def summary(rows):
	if not rows:
		return []
	return [
		{
			"label": _("Locations"),
			"value": len({r.location for r in rows}),
			"datatype": "Int",
			"indicator": "blue",
		},
		{
			"label": _("Items"),
			"value": len({r.item_code for r in rows}),
			"datatype": "Int",
			"indicator": "blue",
		},
		{
			"label": _("Units"),
			"value": sum(flt(r.qty) for r in rows),
			"datatype": "Float",
			"indicator": "green",
		},
		{
			"label": _("Reserved"),
			"value": sum(flt(r.reserved_qty) for r in rows),
			"datatype": "Float",
			"indicator": "orange",
		},
		{
			"label": _("Value"),
			"value": sum(flt(r.value) for r in rows),
			"datatype": "Currency",
			"indicator": "green",
		},
	]
