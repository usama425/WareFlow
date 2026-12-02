# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from ware_flow.utils.reports import conditions, pct

GROUPS = {
	"Zone": "l.zone",
	"Aisle": "l.aisle",
	"Location Type": "l.location_type",
	"Level": "l.level",
	"Warehouse": "l.warehouse",
}


def execute(filters=None):
	"""How much of the racking is used: locations occupied, how full they are and the space left."""
	filters = frappe._dict(filters or {})
	group_by = filters.group_by if filters.group_by in GROUPS else "Zone"
	where, values = conditions(
		filters,
		{"warehouse": "l.warehouse", "zone": "l.zone", "location_type": "l.location_type"},
		"l.warehouse",
	)
	rows = frappe.db.sql(
		f"""select {GROUPS[group_by]} as grp, count(*) as locations, sum(l.qty_on_hand > 0) as occupied,
			sum(l.occupancy = 'Full') as full_locations, sum(l.status = 'Blocked') as blocked,
			avg(case when l.qty_on_hand > 0 then l.fill_percent end) as fill_occupied, avg(l.fill_percent) as fill_all,
			sum(l.used_volume) as used_volume, sum(l.max_volume) as max_volume,
			sum(l.used_weight) as used_weight, sum(l.max_weight) as max_weight, sum(l.qty_on_hand) as units
		from `tabWMS Location` l
		where l.location_type in ('Storage', 'Pick Face', 'Bulk'){where}
		group by grp order by grp""",
		values,
		as_dict=True,
	)
	for r in rows:
		r.group = r.grp if r.grp not in (None, "") else _("Not set")
		r.empty = int(r.locations or 0) - int(r.occupied or 0)
		r.occupied_percent = pct(flt(r.occupied), flt(r.locations))
		r.fill_occupied = flt(r.fill_occupied, 1)
		r.fill_all = flt(r.fill_all, 1)
		r.volume_percent = pct(flt(r.used_volume), flt(r.max_volume))
		r.free_volume = max(flt(r.max_volume) - flt(r.used_volume), 0) if flt(r.max_volume) else None
	chart = None
	if rows:
		chart = {
			"data": {
				"labels": [str(r.group) for r in rows],
				"datasets": [
					{"name": _("Locations occupied %"), "values": [flt(r.occupied_percent) for r in rows]},
					{"name": _("Average fill %"), "values": [flt(r.fill_all) for r in rows]},
				],
			},
			"type": "bar",
			"colors": ["#1c7ed6", "#fab005"],
		}
	total = sum(int(r.locations or 0) for r in rows)
	used = sum(int(r.occupied or 0) for r in rows)
	summary = [
		{"label": _("Locations"), "value": total, "datatype": "Int", "indicator": "blue"},
		{
			"label": _("Occupied"),
			"value": pct(used, total) or 0,
			"datatype": "Percent",
			"indicator": "orange",
		},
		{"label": _("Empty locations"), "value": total - used, "datatype": "Int", "indicator": "green"},
		{
			"label": _("Full locations"),
			"value": sum(int(r.full_locations or 0) for r in rows),
			"datatype": "Int",
			"indicator": "red",
		},
	]
	return columns(group_by), rows, None, chart, summary


def columns(group_by):
	group = {"fieldname": "group", "label": _(group_by), "fieldtype": "Data", "width": 150}
	if group_by == "Zone":
		group.update(fieldtype="Link", options="WMS Zone")
	return [
		group,
		{"fieldname": "locations", "label": _("Locations"), "fieldtype": "Int", "width": 90},
		{"fieldname": "occupied", "label": _("Occupied"), "fieldtype": "Int", "width": 90},
		{"fieldname": "empty", "label": _("Empty"), "fieldtype": "Int", "width": 80},
		{"fieldname": "full_locations", "label": _("Full"), "fieldtype": "Int", "width": 70},
		{"fieldname": "blocked", "label": _("Blocked"), "fieldtype": "Int", "width": 80},
		{"fieldname": "occupied_percent", "label": _("Occupied %"), "fieldtype": "Percent", "width": 100},
		{"fieldname": "fill_all", "label": _("Average Fill %"), "fieldtype": "Percent", "width": 115},
		{
			"fieldname": "fill_occupied",
			"label": _("Fill of Occupied %"),
			"fieldtype": "Percent",
			"width": 135,
		},
		{
			"fieldname": "used_volume",
			"label": _("Used m³"),
			"fieldtype": "Float",
			"precision": 2,
			"width": 90,
		},
		{
			"fieldname": "max_volume",
			"label": _("Capacity m³"),
			"fieldtype": "Float",
			"precision": 2,
			"width": 100,
		},
		{"fieldname": "volume_percent", "label": _("Volume Used %"), "fieldtype": "Percent", "width": 115},
		{
			"fieldname": "free_volume",
			"label": _("Free m³"),
			"fieldtype": "Float",
			"precision": 2,
			"width": 90,
		},
		{"fieldname": "units", "label": _("Units Stored"), "fieldtype": "Float", "width": 105},
	]
