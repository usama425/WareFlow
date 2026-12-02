# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.calculations import replenish_qty
from ware_flow.utils.reports import conditions


def execute(filters=None):
	"""Pick faces against their minimum and maximum: what they hold, what is on its way, what reserve stock could
	refill them, and how much to move."""
	filters = frappe._dict(filters or {})
	where, values = conditions(
		filters, {"warehouse": "l.warehouse", "zone": "l.zone", "item_code": "sl.parent"}, "l.warehouse"
	)
	slots = frappe.db.sql(
		f"""select sl.parent as item_code, p.item_name, p.case_qty, sl.location, sl.min_qty, sl.max_qty, l.warehouse, l.zone, l.status,
			(select coalesce(sum(s.qty), 0) from `tabWMS Location Stock` s where s.location = sl.location and s.item_code = sl.parent) as on_hand,
			(select coalesce(sum(s.reserved_qty), 0) from `tabWMS Location Stock` s where s.location = sl.location and s.item_code = sl.parent) as reserved,
			(select coalesce(sum(m.qty), 0) from `tabWMS Move Task` m where m.to_location = sl.location and m.item_code = sl.parent
				and m.task_type = 'Replenishment' and m.status in ('Open', 'In Progress')) as on_the_way,
			(select coalesce(sum(s.qty - s.reserved_qty), 0) from `tabWMS Location Stock` s join `tabWMS Location` r on r.name = s.location
				where s.item_code = sl.parent and s.warehouse = l.warehouse and r.location_type in ('Storage', 'Bulk') and r.status = 'Active') as in_reserve
		from `tabWMS Item Slot` sl
		join `tabWMS Item Profile` p on p.name = sl.parent and sl.parenttype = 'WMS Item Profile'
		join `tabWMS Location` l on l.name = sl.location
		where sl.is_active = 1{where}
		order by l.warehouse, l.pick_sequence, sl.location""",
		values,
		as_dict=True,
	)
	rows = []
	for r in slots:
		need = replenish_qty(
			flt(r.on_hand), flt(r.on_the_way), flt(r.min_qty), flt(r.max_qty), flt(r.case_qty)
		)
		r.suggested = min(need, flt(r.in_reserve)) if need else 0
		r.fill_percent = round(flt(r.on_hand) / flt(r.max_qty) * 100, 1) if flt(r.max_qty) else None
		r.state = (
			_("Empty")
			if flt(r.on_hand) <= 0
			else _("Below minimum")
			if flt(r.on_hand) <= flt(r.min_qty)
			else _("OK")
		)
		if need and flt(r.in_reserve) <= 0:
			r.state = _("No reserve stock")
		if filters.needs_only and not need:
			continue
		rows.append(r)
	summary = [
		{"label": _("Pick faces"), "value": len(slots), "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Need replenishing"),
			"value": sum(1 for r in rows if flt(r.suggested) > 0),
			"datatype": "Int",
			"indicator": "orange",
		},
		{
			"label": _("Empty"),
			"value": sum(1 for r in slots if flt(r.on_hand) <= 0),
			"datatype": "Int",
			"indicator": "red",
		},
	]
	return columns(), rows, None, None, summary


def columns():
	return [
		{
			"fieldname": "location",
			"label": _("Pick Face"),
			"fieldtype": "Link",
			"options": "WMS Location",
			"width": 140,
		},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 160},
		{"fieldname": "on_hand", "label": _("On Hand"), "fieldtype": "Float", "width": 85},
		{"fieldname": "reserved", "label": _("Reserved"), "fieldtype": "Float", "width": 85},
		{"fieldname": "min_qty", "label": _("Min"), "fieldtype": "Float", "width": 70},
		{"fieldname": "max_qty", "label": _("Max"), "fieldtype": "Float", "width": 70},
		{"fieldname": "fill_percent", "label": _("Fill %"), "fieldtype": "Percent", "width": 75},
		{"fieldname": "on_the_way", "label": _("On the Way"), "fieldtype": "Float", "width": 95},
		{"fieldname": "in_reserve", "label": _("In Reserve"), "fieldtype": "Float", "width": 95},
		{"fieldname": "suggested", "label": _("Move Now"), "fieldtype": "Float", "width": 90},
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 130},
		{"fieldname": "zone", "label": _("Zone"), "fieldtype": "Link", "options": "WMS Zone", "width": 100},
	]
