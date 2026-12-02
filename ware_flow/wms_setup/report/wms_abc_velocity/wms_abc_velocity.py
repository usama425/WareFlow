# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.reports import pct


def execute(filters=None):
	"""Items by how often they are picked, with slotting advice: fast movers belong in pick faces near the dock,
	slow movers don't need one."""
	filters = frappe._dict(filters or {})
	values = {}
	where = ""
	if filters.velocity_class:
		where += " and p.velocity_class = %(velocity_class)s"
		values["velocity_class"] = filters.velocity_class
	if filters.item_group:
		where += " and p.item_group = %(item_group)s"
		values["item_group"] = filters.item_group
	stock_where = ""
	if filters.warehouse:
		stock_where = " and s.warehouse = %(warehouse)s"
		values["warehouse"] = filters.warehouse
	rows = frappe.db.sql(
		f"""select p.name as item_code, p.item_name, p.item_group, p.velocity_class, p.picks_90d, p.units_90d,
			p.last_picked_on, p.storage_class,
			(select count(*) from `tabWMS Item Slot` sl where sl.parent = p.name and sl.parenttype = 'WMS Item Profile' and sl.is_active = 1) as slots,
			(select coalesce(sum(s.qty), 0) from `tabWMS Location Stock` s join `tabWMS Location` l on l.name = s.location
				where s.item_code = p.name and l.location_type = 'Pick Face'{stock_where}) as pick_face_qty,
			(select coalesce(sum(s.qty), 0) from `tabWMS Location Stock` s join `tabWMS Location` l on l.name = s.location
				where s.item_code = p.name and l.location_type in ('Storage', 'Bulk'){stock_where}) as reserve_qty,
			(select count(distinct s.location) from `tabWMS Location Stock` s where s.item_code = p.name and s.qty > 0{stock_where}) as locations
		from `tabWMS Item Profile` p
		where 1 = 1{where}
		order by p.picks_90d desc, p.name""",
		values,
		as_dict=True,
	)
	total = sum(flt(r.picks_90d) for r in rows)
	running = 0.0
	for r in rows:
		running += flt(r.picks_90d)
		r.share = pct(flt(r.picks_90d), total)
		r.cumulative = pct(running, total)
		if r.velocity_class == "A" and not r.slots:
			r.advice = _("Give it a pick face")
		elif r.velocity_class == "A" and flt(r.pick_face_qty) <= 0 and flt(r.reserve_qty) > 0:
			r.advice = _("Replenish the pick face")
		elif r.velocity_class == "C" and r.slots:
			r.advice = _("Free its pick face for a faster item")
		elif flt(r.locations) > 3:
			r.advice = _("Consolidate: stored in {0} locations").format(int(r.locations))
		else:
			r.advice = ""
	chart = None
	if rows:
		counts = {c: sum(1 for r in rows if r.velocity_class == c) for c in ("A", "B", "C")}
		chart = {
			"data": {
				"labels": ["A", "B", "C"],
				"datasets": [{"name": _("Items"), "values": [counts["A"], counts["B"], counts["C"]]}],
			},
			"type": "donut",
			"colors": ["#2f9e44", "#1c7ed6", "#adb5bd"],
		}
	return columns(), rows, None, chart


def columns():
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 170},
		{"fieldname": "velocity_class", "label": _("Class"), "fieldtype": "Data", "width": 60},
		{"fieldname": "picks_90d", "label": _("Picks"), "fieldtype": "Int", "width": 70},
		{"fieldname": "units_90d", "label": _("Units Picked"), "fieldtype": "Float", "width": 100},
		{"fieldname": "share", "label": _("Share of Picks %"), "fieldtype": "Percent", "width": 120},
		{"fieldname": "cumulative", "label": _("Cumulative %"), "fieldtype": "Percent", "width": 110},
		{"fieldname": "last_picked_on", "label": _("Last Picked"), "fieldtype": "Date", "width": 100},
		{"fieldname": "slots", "label": _("Pick Faces"), "fieldtype": "Int", "width": 85},
		{"fieldname": "pick_face_qty", "label": _("In Pick Faces"), "fieldtype": "Float", "width": 105},
		{"fieldname": "reserve_qty", "label": _("In Reserve"), "fieldtype": "Float", "width": 95},
		{"fieldname": "locations", "label": _("Locations"), "fieldtype": "Int", "width": 85},
		{"fieldname": "advice", "label": _("Advice"), "fieldtype": "Data", "width": 230},
	]
