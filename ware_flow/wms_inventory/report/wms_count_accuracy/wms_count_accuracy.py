# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.reports import conditions, pct, period

GROUPS = {
	"Count": "c.name",
	"Zone": "l.zone",
	"Count Type": "c.count_type",
	"Counter": "cl.counted_by",
	"Month": "date_format(c.counted_on, '%%Y-%%m')",
}


def execute(filters=None):
	"""Inventory record accuracy of posted counts: exact matches, lines within tolerance and what the
	differences were worth."""
	filters = frappe._dict(filters or {})
	_from, _to, start, end = period(filters, 90)
	group_by = filters.group_by if filters.group_by in GROUPS else "Count"
	where, values = conditions(
		filters, {"warehouse": "c.warehouse", "count_type": "c.count_type"}, "c.warehouse"
	)
	values.update(start=start, end=end)
	key = GROUPS[group_by]
	rows = frappe.db.sql(
		f"""select {key} as grp, count(*) as lines, sum(abs(cl.variance) < 0.000001) as exact,
			sum(abs(cl.variance) >= 0.000001) as variance_lines, sum(cl.variance) as variance_qty,
			sum(cl.variance_value) as variance_value, sum(abs(cl.variance_value)) as absolute_value,
			sum(cl.found_in_count) as found, sum(cl.recounted) as recounted,
			count(distinct c.name) as counts, max(c.counted_on) as last_counted, avg(c.accuracy) as tolerance_accuracy
		from `tabWMS Count Line` cl
		join `tabWMS Cycle Count` c on c.name = cl.parent and cl.parenttype = 'WMS Cycle Count'
		left join `tabWMS Location` l on l.name = cl.location
		where c.status = 'Posted' and ifnull(cl.item_code, '') != '' and c.counted_on between %(start)s and %(end)s{where}
		group by grp order by last_counted desc""",
		values,
		as_dict=True,
	)
	for r in rows:
		r.group = r.grp or _("Not set")
		r.exact_percent = pct(flt(r.exact), flt(r.lines))
		r.tolerance_accuracy = flt(r.tolerance_accuracy, 1)
	chart = None
	if rows and group_by != "Count":
		top = rows[:12]
		chart = {
			"data": {
				"labels": [str(r.group) for r in top],
				"datasets": [
					{"name": _("Exact match %"), "values": [flt(r.exact_percent) for r in top]},
					{"name": _("Within tolerance %"), "values": [flt(r.tolerance_accuracy) for r in top]},
				],
			},
			"type": "bar",
			"colors": ["#1c7ed6", "#2f9e44"],
		}
	lines = sum(flt(r.lines) for r in rows)
	summary = [
		{"label": _("Lines counted"), "value": lines, "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Exact match"),
			"value": pct(sum(flt(r.exact) for r in rows), lines) or 0,
			"datatype": "Percent",
			"indicator": "green",
		},
		{
			"label": _("Net difference"),
			"value": sum(flt(r.variance_value) for r in rows),
			"datatype": "Currency",
			"indicator": "orange",
		},
		{
			"label": _("Absolute difference"),
			"value": sum(flt(r.absolute_value) for r in rows),
			"datatype": "Currency",
			"indicator": "red",
		},
	]
	return columns(group_by), rows, None, chart, summary


def columns(group_by):
	group = {"fieldname": "group", "label": _(group_by), "fieldtype": "Data", "width": 160}
	if group_by == "Count":
		group.update(fieldtype="Link", options="WMS Cycle Count")
	elif group_by == "Zone":
		group.update(fieldtype="Link", options="WMS Zone")
	return [
		group,
		{"fieldname": "counts", "label": _("Counts"), "fieldtype": "Int", "width": 70},
		{"fieldname": "lines", "label": _("Lines"), "fieldtype": "Int", "width": 70},
		{"fieldname": "variance_lines", "label": _("With Difference"), "fieldtype": "Int", "width": 115},
		{"fieldname": "exact_percent", "label": _("Exact Match %"), "fieldtype": "Percent", "width": 115},
		{
			"fieldname": "tolerance_accuracy",
			"label": _("Within Tolerance %"),
			"fieldtype": "Percent",
			"width": 140,
		},
		{"fieldname": "recounted", "label": _("Recounted"), "fieldtype": "Int", "width": 90},
		{"fieldname": "found", "label": _("Found Unexpected"), "fieldtype": "Int", "width": 125},
		{"fieldname": "variance_qty", "label": _("Net Qty Difference"), "fieldtype": "Float", "width": 135},
		{"fieldname": "variance_value", "label": _("Net Value"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "absolute_value", "label": _("Absolute Value"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "last_counted", "label": _("Last Counted"), "fieldtype": "Datetime", "width": 150},
	]
