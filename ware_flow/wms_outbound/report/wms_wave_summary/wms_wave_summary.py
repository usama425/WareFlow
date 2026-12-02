# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, get_datetime

from ware_flow.utils.reports import conditions, period


def execute(filters=None):
	"""Every wave of the period: its size, the route WareFlow planned against picking order by order, the time
	it really took and how many picks came up short."""
	filters = frappe._dict(filters or {})
	from_date, to_date, _start, _end = period(filters, 30)
	where, values = conditions(
		filters,
		{"warehouse": "w.warehouse", "status": "w.status", "assigned_to": "w.assigned_to"},
		"w.warehouse",
	)
	values.update(from_date=from_date, to_date=to_date)
	rows = frappe.db.sql(
		f"""select w.name, w.status, w.planned_date, w.priority, w.wave_type, w.assigned_to, w.pack_station,
			(select count(*) from `tabWMS Wave Order` o where o.parent = w.name and o.parenttype = 'WMS Pick Wave') as orders,
			w.total_lines, w.picked_lines, w.short_lines, w.total_qty, w.picked_qty, w.route_distance,
			w.unoptimised_distance, w.distance_saved, w.estimated_minutes, w.released_on, w.picked_on, w.completed_on,
			w.progress, w.route_method, w.warehouse
		from `tabWMS Pick Wave` w
		where w.planned_date between %(from_date)s and %(to_date)s{where}
		order by w.planned_date desc, w.name desc""",
		values,
		as_dict=True,
	)
	for r in rows:
		r.actual_minutes = (
			round((get_datetime(r.picked_on) - get_datetime(r.released_on)).total_seconds() / 60.0)
			if r.released_on and r.picked_on
			else None
		)
		r.metres_saved = (
			max(flt(r.unoptimised_distance) - flt(r.route_distance), 0) if r.route_distance else None
		)
	done = [r for r in rows if r.route_distance]
	summary = [
		{"label": _("Waves"), "value": len(rows), "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Metres walked (planned)"),
			"value": sum(flt(r.route_distance) for r in done),
			"datatype": "Float",
			"indicator": "blue",
		},
		{
			"label": _("Metres saved by routing"),
			"value": sum(flt(r.metres_saved) for r in done),
			"datatype": "Float",
			"indicator": "green",
		},
		{
			"label": _("Short picks"),
			"value": sum(int(r.short_lines or 0) for r in rows),
			"datatype": "Int",
			"indicator": "red",
		},
	]
	return columns(), rows, None, None, summary


def columns():
	return [
		{
			"fieldname": "name",
			"label": _("Wave"),
			"fieldtype": "Link",
			"options": "WMS Pick Wave",
			"width": 140,
		},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		{"fieldname": "planned_date", "label": _("Date"), "fieldtype": "Date", "width": 95},
		{"fieldname": "priority", "label": _("Priority"), "fieldtype": "Data", "width": 80},
		{"fieldname": "orders", "label": _("Orders"), "fieldtype": "Int", "width": 70},
		{"fieldname": "total_lines", "label": _("Picks"), "fieldtype": "Int", "width": 70},
		{"fieldname": "short_lines", "label": _("Short"), "fieldtype": "Int", "width": 65},
		{"fieldname": "picked_qty", "label": _("Units Picked"), "fieldtype": "Float", "width": 100},
		{"fieldname": "progress", "label": _("Progress %"), "fieldtype": "Percent", "width": 95},
		{
			"fieldname": "route_distance",
			"label": _("Route (m)"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 90,
		},
		{
			"fieldname": "unoptimised_distance",
			"label": _("Order by Order (m)"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 135,
		},
		{"fieldname": "distance_saved", "label": _("Saved %"), "fieldtype": "Percent", "width": 85},
		{
			"fieldname": "estimated_minutes",
			"label": _("Planned (min)"),
			"fieldtype": "Float",
			"precision": 0,
			"width": 105,
		},
		{"fieldname": "actual_minutes", "label": _("Took (min)"), "fieldtype": "Int", "width": 90},
		{
			"fieldname": "assigned_to",
			"label": _("Picker"),
			"fieldtype": "Link",
			"options": "User",
			"width": 150,
		},
		{"fieldname": "route_method", "label": _("Routing"), "fieldtype": "Data", "width": 170},
	]
