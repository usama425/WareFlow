"""Velocity (ABC) classes from how often items are picked, and the warehouse figures shown on WMS Warehouse."""

import frappe
from frappe.utils import add_days, cint, flt, now_datetime, nowdate

from ware_flow.utils.calculations import abc_classes
from ware_flow.utils.settings import setting_float, setting_int


def refresh_velocity() -> dict:
	"""Count picks per item over the velocity period, classify them A/B/C and give each location the class of
	the fastest item it holds. Items picked without a profile get one."""
	since = add_days(nowdate(), -setting_int("velocity_days", 90))
	rows = frappe.db.sql(
		"""select item_code, count(*) as picks, sum(picked_qty) as units, max(date(picked_at)) as last_picked
		from `tabWMS Pick Line` where parenttype = 'WMS Pick Wave' and picked_qty > 0 and picked_at >= %s
		group by item_code""",
		since,
		as_dict=True,
	)
	profiles = set(frappe.get_all("WMS Item Profile", pluck="name"))
	picks = {r.item_code: cint(r.picks) for r in rows}
	for code in profiles:
		picks.setdefault(code, 0)
	classes = abc_classes(picks, setting_float("abc_a_percent", 80), setting_float("abc_b_percent", 95))
	stats = {r.item_code: r for r in rows}
	today = nowdate()
	for code, cls in classes.items():
		values = {
			"velocity_class": cls,
			"picks_90d": picks.get(code, 0),
			"units_90d": flt((stats.get(code) or {}).get("units")),
			"last_picked_on": (stats.get(code) or {}).get("last_picked"),
			"velocity_updated_on": today,
		}
		if code in profiles:
			frappe.db.set_value("WMS Item Profile", code, values, update_modified=False)
		elif frappe.db.exists("Item", code):
			doc = frappe.get_doc({"doctype": "WMS Item Profile", "item_code": code, **values})
			doc.flags.ignore_permissions = True
			doc.insert()
	frappe.db.sql(
		"""update `tabWMS Location` l set l.velocity_class = (
			select min(p.velocity_class) from `tabWMS Location Stock` s
			join `tabWMS Item Profile` p on p.name = s.item_code
			where s.location = l.name and s.qty > 0 and ifnull(p.velocity_class, '') != '')"""
	)
	return classes


def refresh_warehouse_stats(warehouse: str) -> None:
	counts = frappe.db.sql(
		"""select count(*) as total, sum(qty_on_hand > 0) as used, avg(fill_percent) as fill
		from `tabWMS Location` where warehouse = %s and location_type in ('Storage', 'Pick Face', 'Bulk')""",
		warehouse,
		as_dict=True,
	)[0]
	frappe.db.set_value(
		"WMS Warehouse",
		warehouse,
		{
			"location_count": cint(counts.total),
			"occupied_locations": cint(counts.used),
			"fill_percent": round(flt(counts.fill), 1),
			"open_putaways": frappe.db.count(
				"WMS Putaway Task", {"warehouse": warehouse, "status": ("in", ("Open", "In Progress"))}
			),
			"open_pick_lines": frappe.db.sql(
				"""select count(*) from `tabWMS Pick Line` l join `tabWMS Pick Wave` w on w.name = l.parent
				where w.warehouse = %s and l.status = 'Open'""",
				warehouse,
			)[0][0],
			"stats_updated_on": now_datetime(),
		},
		update_modified=False,
	)
