# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.reports import conditions, pct, period

GROUPS = {
	"Day": "date(t.completed_on)",
	"Operator": "t.completed_by",
	"Item": "t.item_code",
	"Override Reason": "t.override_reason",
	"Zone": "l.zone",
}


def execute(filters=None):
	"""Finished putaways: how fast goods got from the dock into stock, and how often the suggestion was followed."""
	filters = frappe._dict(filters or {})
	_from, _to, start, end = period(filters, 30)
	group_by = filters.group_by if filters.group_by in GROUPS else "Day"
	where, values = conditions(
		filters,
		{"warehouse": "t.warehouse", "item_code": "t.item_code", "completed_by": "t.completed_by"},
		"t.warehouse",
	)
	values.update(start=start, end=end)
	rows = frappe.db.sql(
		f"""select {GROUPS[group_by]} as grp, count(*) as tasks, sum(t.qty) as units,
			avg(t.dock_to_stock_minutes) as avg_minutes, max(t.dock_to_stock_minutes) as max_minutes,
			sum(t.followed_suggestion) as followed, sum(ifnull(t.suggested_location, '') = '') as unsuggested,
			sum(ifnull(t.override_reason, '') != '') as overridden
		from `tabWMS Putaway Task` t
		left join `tabWMS Location` l on l.name = t.to_location
		where t.status = 'Done' and t.completed_on between %(start)s and %(end)s{where}
		group by grp order by grp""",
		values,
		as_dict=True,
	)
	for r in rows:
		r.group = r.grp if r.grp not in (None, "") else _("Not set")
		suggested = flt(r.tasks) - flt(r.unsuggested)
		r.followed_percent = pct(flt(r.followed), suggested)
		r.avg_minutes = flt(r.avg_minutes, 0)
		if group_by == "Operator" and r.grp:
			r.group = frappe.utils.get_fullname(r.grp)
	chart = None
	if rows and group_by == "Day":
		chart = {
			"data": {
				"labels": [frappe.utils.formatdate(r.grp) for r in rows],
				"datasets": [
					{"name": _("Putaways"), "values": [int(r.tasks) for r in rows], "chartType": "bar"},
					{
						"name": _("Avg. dock to stock (min)"),
						"values": [flt(r.avg_minutes) for r in rows],
						"chartType": "line",
					},
				],
			},
			"type": "axis-mixed",
			"colors": ["#1c7ed6", "#f76707"],
		}
	tasks = sum(int(r.tasks) for r in rows)
	minutes = sum(flt(r.avg_minutes) * int(r.tasks) for r in rows)
	summary = [
		{"label": _("Putaways"), "value": tasks, "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Avg. dock to stock (min)"),
			"value": round(minutes / tasks) if tasks else 0,
			"datatype": "Int",
			"indicator": "orange",
		},
		{
			"label": _("Suggestion followed"),
			"value": pct(sum(flt(r.followed) for r in rows), tasks - sum(flt(r.unsuggested) for r in rows))
			or 0,
			"datatype": "Percent",
			"indicator": "green",
		},
	]
	return columns(group_by), rows, None, chart, summary


def columns(group_by):
	return [
		{
			"fieldname": "group",
			"label": _(group_by),
			"fieldtype": "Date" if group_by == "Day" else "Data",
			"width": 160,
		},
		{"fieldname": "tasks", "label": _("Putaways"), "fieldtype": "Int", "width": 90},
		{"fieldname": "units", "label": _("Units"), "fieldtype": "Float", "width": 90},
		{
			"fieldname": "avg_minutes",
			"label": _("Avg. Dock to Stock (min)"),
			"fieldtype": "Int",
			"width": 175,
		},
		{"fieldname": "max_minutes", "label": _("Longest (min)"), "fieldtype": "Int", "width": 110},
		{
			"fieldname": "followed_percent",
			"label": _("Suggestion Followed %"),
			"fieldtype": "Percent",
			"width": 160,
		},
		{"fieldname": "overridden", "label": _("Overridden"), "fieldtype": "Int", "width": 95},
		{"fieldname": "unsuggested", "label": _("No Suggestion"), "fieldtype": "Int", "width": 110},
	]
