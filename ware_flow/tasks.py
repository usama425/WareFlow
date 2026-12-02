"""Scheduled jobs. Each warehouse is handled on its own, so a problem in one never stops the others."""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, flt, now_datetime, nowdate

from ware_flow.utils.settings import setting_int


def _warehouses() -> list[str]:
	return frappe.get_all("WMS Warehouse", filters={"enabled": 1}, pluck="name", order_by="name asc")


def _each_warehouse(fn, title: str) -> None:
	for warehouse in _warehouses():
		frappe.db.savepoint("ware_flow_job")
		try:
			fn(warehouse)
		except Exception:
			frappe.db.rollback(save_point="ware_flow_job")
			frappe.log_error(title=f"WareFlow: {title} failed for {warehouse}")


# ---------------------------------------------------------------- hourly
def check_replenishment():
	from ware_flow.utils import replenishment

	_each_warehouse(replenishment.check_warehouse, "replenishment")


def refresh_warehouse_stats():
	from ware_flow.utils import velocity

	_each_warehouse(velocity.refresh_warehouse_stats, "warehouse figures")


def alert_overdue_tasks():
	"""Tell supervisors about putaway and move tasks that crossed the overdue limit in the last hour (each task
	is reported once)."""
	from ware_flow.utils.notify import notify, users_with_roles

	hours = setting_int("task_overdue_hours", 4)
	if not hours:
		return
	now = now_datetime()
	window = (add_to_date(now, hours=-(hours + 1)), add_to_date(now, hours=-hours))
	overdue: dict = {}
	for doctype in ("WMS Putaway Task", "WMS Move Task"):
		for t in frappe.get_all(
			doctype,
			filters={"status": ("in", ("Open", "In Progress")), "creation": ("between", window)},
			fields=["name", "warehouse"],
		):
			overdue.setdefault(t.warehouse, []).append((doctype, t.name))
	supervisors = users_with_roles(("WMS Supervisor", "WMS Manager"))
	for warehouse, tasks in overdue.items():
		doctype, name = tasks[0]
		notify(
			supervisors,
			_("{0} task(s) in {1} are open for more than {2} hours").format(len(tasks), warehouse, hours),
			", ".join(n for _d, n in tasks[:20]),
			doctype,
			name,
		)


def mark_no_shows():
	"""Appointments still waiting two hours after their slot ended didn't come."""
	cutoff = add_to_date(now_datetime(), hours=-2)
	for name in frappe.get_all(
		"WMS Dock Appointment", filters={"status": "Scheduled", "scheduled_end": ("<", cutoff)}, pluck="name"
	):
		doc = frappe.get_doc("WMS Dock Appointment", name)
		doc.flags.ignore_permissions = True
		try:
			doc.update_status("No Show")
		except Exception:
			frappe.log_error(title=f"WareFlow: could not mark {name} as a no-show")


# ---------------------------------------------------------------- daily
def refresh_velocity():
	from ware_flow.utils import velocity

	try:
		velocity.refresh_velocity()
	except Exception:
		frappe.log_error(title="WareFlow: velocity classes failed")


def plan_cycle_counts():
	if not setting_int("plan_counts_daily", 1):
		return
	from ware_flow.utils import counting

	_each_warehouse(counting.plan_due, "cycle count planning")


def clean_scan_log():
	days = setting_int("scan_log_days", 90)
	if days:
		frappe.db.delete("WMS Scan Log", {"creation": ("<", add_days(nowdate(), -days))})


# ---------------------------------------------------------------- 07:00
def digest_figures(warehouse: str, day) -> dict:
	"""Yesterday in one warehouse: what came in, what went out, how the counts went and what is waiting."""
	start, end = f"{day} 00:00:00", f"{day} 23:59:59"
	putaway = frappe.db.sql(
		"""select count(*), coalesce(avg(dock_to_stock_minutes), 0), coalesce(sum(followed_suggestion), 0)
		from `tabWMS Putaway Task` where warehouse = %s and status = 'Done' and completed_on between %s and %s""",
		(warehouse, start, end),
	)[0]
	picks = frappe.db.sql(
		"""select count(*), coalesce(sum(l.status = 'Short'), 0)
		from `tabWMS Pick Line` l join `tabWMS Pick Wave` w on w.name = l.parent
		where w.warehouse = %s and l.picked_at between %s and %s""",
		(warehouse, start, end),
	)[0]
	counts = frappe.db.sql(
		"""select count(*), coalesce(avg(accuracy), 0), coalesce(sum(variance_value), 0)
		from `tabWMS Cycle Count` where warehouse = %s and status = 'Posted' and modified between %s and %s""",
		(warehouse, start, end),
	)[0]
	return {
		"warehouse": warehouse,
		"putaways": cint(putaway[0]),
		"dock_to_stock": round(flt(putaway[1])),
		"followed": round(flt(putaway[2]) / cint(putaway[0]) * 100) if cint(putaway[0]) else None,
		"picks": cint(picks[0]),
		"shorts": cint(picks[1]),
		"shipped": frappe.db.count(
			"WMS Packing",
			{
				"warehouse": warehouse,
				"status": ("in", ("Packed", "Shipped")),
				"completed_on": ("between", (start, end)),
			},
		),
		"counts": cint(counts[0]),
		"accuracy": round(flt(counts[1]), 1) if cint(counts[0]) else None,
		"count_value": flt(counts[2]),
		"open_putaways": frappe.db.count(
			"WMS Putaway Task", {"warehouse": warehouse, "status": ("in", ("Open", "In Progress"))}
		),
		"open_exceptions": frappe.db.count(
			"WMS Exception", {"warehouse": warehouse, "status": ("in", ("Open", "In Progress"))}
		),
		"to_approve": frappe.db.count(
			"WMS Cycle Count", {"warehouse": warehouse, "status": "Pending Approval"}
		),
	}


def send_daily_digest():
	from ware_flow.utils import emails

	day = add_days(nowdate(), -1)
	figures = []
	for warehouse in _warehouses():
		try:
			row = digest_figures(warehouse, day)
		except Exception:
			frappe.log_error(title=f"WareFlow: digest figures failed for {warehouse}")
			continue
		if any(
			row[k]
			for k in (
				"putaways",
				"picks",
				"shipped",
				"counts",
				"open_putaways",
				"open_exceptions",
				"to_approve",
			)
		):
			figures.append(row)
	emails.daily_digest(figures)
