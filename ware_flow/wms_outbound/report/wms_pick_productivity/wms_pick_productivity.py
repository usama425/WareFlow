# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime

from ware_flow.utils.reports import conditions, pct, period


def execute(filters=None):
	"""Picks per picker (or per day): lines, units, short picks and picks per hour of picking time. Picking time
	is the span between a picker's first and last pick of each day."""
	filters = frappe._dict(filters or {})
	_from, _to, start, end = period(filters, 14)
	by_day = filters.group_by == "Day"
	where, values = conditions(filters, {"warehouse": "w.warehouse"}, "w.warehouse")
	values.update(start=start, end=end)
	picks = frappe.db.sql(
		f"""select l.picked_by, date(l.picked_at) as day, count(*) as lines, sum(l.picked_qty) as units,
			sum(l.status = 'Short') as shorts, count(distinct l.parent) as waves, count(distinct l.location) as stops,
			min(l.picked_at) as first_pick, max(l.picked_at) as last_pick
		from `tabWMS Pick Line` l join `tabWMS Pick Wave` w on w.name = l.parent and l.parenttype = 'WMS Pick Wave'
		where l.status in ('Picked', 'Short') and l.picked_at between %(start)s and %(end)s and ifnull(l.picked_by, '') != ''{where}
		group by l.picked_by, date(l.picked_at)""",
		values,
		as_dict=True,
	)
	groups: dict = {}
	for p in picks:
		key = str(p.day) if by_day else p.picked_by
		g = groups.setdefault(
			key,
			frappe._dict(
				group=key, lines=0, units=0.0, shorts=0, waves=0, minutes=0.0, days=set(), pickers=set()
			),
		)
		g.lines += cint(p.lines)
		g.units += flt(p.units)
		g.shorts += cint(p.shorts)
		g.waves += cint(p.waves)
		g.minutes += max((get_datetime(p.last_pick) - get_datetime(p.first_pick)).total_seconds() / 60.0, 0)
		g.days.add(str(p.day))
		g.pickers.add(p.picked_by)
	rows = []
	for g in sorted(groups.values(), key=lambda g: g.group if by_day else -g.lines):
		hours = g.minutes / 60.0
		rows.append(
			{
				"group": g.group,
				"picker_name": None if by_day else frappe.utils.get_fullname(g.group),
				"lines": g.lines,
				"units": g.units,
				"shorts": g.shorts,
				"short_percent": pct(g.shorts, g.lines),
				"days": len(g.days),
				"pickers": len(g.pickers),
				"hours": round(hours, 1),
				"per_hour": round(g.lines / hours, 1) if hours >= 0.25 else None,
				"units_per_hour": round(g.units / hours, 1) if hours >= 0.25 else None,
			}
		)
	chart = None
	if rows:
		chart = {
			"data": {
				"labels": [
					frappe.utils.formatdate(r["group"]) if by_day else (r["picker_name"] or r["group"])
					for r in rows[:15]
				],
				"datasets": [{"name": _("Picks"), "values": [r["lines"] for r in rows[:15]]}],
			},
			"type": "bar",
			"colors": ["#7048e8"],
		}
	return columns(by_day), rows, None, chart


def columns(by_day):
	first = (
		[
			{"fieldname": "group", "label": _("Day"), "fieldtype": "Date", "width": 110},
			{"fieldname": "pickers", "label": _("Pickers"), "fieldtype": "Int", "width": 80},
		]
		if by_day
		else [
			{
				"fieldname": "group",
				"label": _("Picker"),
				"fieldtype": "Link",
				"options": "User",
				"width": 180,
			},
			{"fieldname": "picker_name", "label": _("Name"), "fieldtype": "Data", "width": 150},
			{"fieldname": "days", "label": _("Days"), "fieldtype": "Int", "width": 60},
		]
	)
	return [
		*first,
		{"fieldname": "lines", "label": _("Picks"), "fieldtype": "Int", "width": 80},
		{"fieldname": "units", "label": _("Units"), "fieldtype": "Float", "width": 90},
		{"fieldname": "shorts", "label": _("Short Picks"), "fieldtype": "Int", "width": 95},
		{"fieldname": "short_percent", "label": _("Short %"), "fieldtype": "Percent", "width": 80},
		{
			"fieldname": "hours",
			"label": _("Picking Hours"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 110,
		},
		{
			"fieldname": "per_hour",
			"label": _("Picks / Hour"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 100,
		},
		{
			"fieldname": "units_per_hour",
			"label": _("Units / Hour"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 100,
		},
	]
