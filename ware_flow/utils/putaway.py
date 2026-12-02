"""Putaway: where received stock should go, the tasks that take it there, and finishing them."""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime
from frappe.utils.nestedset import get_ancestors_of

from ware_flow.utils import erpnext as erp
from ware_flow.utils import ledger
from ware_flow.utils.calculations import (
	EPS,
	STORAGE_TYPES,
	minutes_between,
	rank_tasks,
	room_for,
	suggest_putaway,
	walk_distance,
)
from ware_flow.utils.notify import publish
from ware_flow.utils.settings import setting_float, setting_int, strategy, wms_warehouse

OPEN = ("Open", "In Progress")
PUTAWAY_TYPES = (*STORAGE_TYPES, "Quarantine")


def item_facts(item_code: str, batch_no: str | None = None) -> dict:
	"""What the putaway rules and capacity checks need to know about an item."""
	profile = (
		frappe.db.get_value(
			"WMS Item Profile",
			item_code,
			["storage_class", "velocity_class", "unit_volume", "unit_weight", "preferred_zone"],
			as_dict=True,
		)
		or frappe._dict()
	)
	item = (
		frappe.db.get_value("Item", item_code, ["item_group", "weight_per_unit", "weight_uom"], as_dict=True)
		or frappe._dict()
	)
	unit_weight = flt(profile.unit_weight)
	if not unit_weight and (item.weight_uom or "").lower() in ("kg", "kilogram", "kilograms"):
		unit_weight = flt(item.weight_per_unit)
	groups = [item.item_group, *get_ancestors_of("Item Group", item.item_group)] if item.item_group else []
	slots = {
		r.location: flt(r.max_qty)
		for r in frappe.get_all(
			"WMS Item Slot",
			filters={"parent": item_code, "parenttype": "WMS Item Profile", "is_active": 1},
			fields=["location", "max_qty"],
		)
		if flt(r.max_qty)
	}
	return {
		"item_code": item_code,
		"item_group": item.item_group,
		"item_groups": groups,
		"storage_class": profile.storage_class or "General",
		"velocity_class": profile.velocity_class,
		"unit_volume": flt(profile.unit_volume),
		"unit_weight": unit_weight,
		"preferred_zone": profile.preferred_zone,
		"slots": slots,
		"batch_no": batch_no,
		"expiry_date": erp.batch_expiry(batch_no),
	}


def location_facts(warehouse: str, names: list[str] | None = None) -> list[dict]:
	"""Every location stock can be put away to, with what it holds and how far it is from the dock."""
	wh = wms_warehouse(warehouse, active_only=False)
	conditions = " and l.name in %(names)s" if names else ""
	rows = frappe.db.sql(
		f"""select l.name, l.zone, l.location_type, l.status, l.max_volume, l.max_weight, l.used_volume,
			l.used_weight, l.max_items, l.item_count, l.allow_mixed_batches, l.storage_class, l.x, l.y,
			l.pick_sequence, z.storage_class as zone_storage_class
		from `tabWMS Location` l left join `tabWMS Zone` z on z.name = l.zone
		where l.warehouse = %(wh)s and l.location_type in %(types)s{conditions}""",
		{"wh": warehouse, "types": PUTAWAY_TYPES, "names": tuple(names or ())},
		as_dict=True,
	)
	held: dict = {}
	for s in frappe.db.sql(
		"""select location, item_code, batch_no, qty from `tabWMS Location Stock`
		where warehouse = %s and qty > 0""",
		warehouse,
		as_dict=True,
	):
		entry = held.setdefault(s.location, {}).setdefault(s.item_code, {"qty": 0.0, "batches": []})
		entry["qty"] += flt(s.qty)
		entry["batches"].append(s.batch_no)
	slotted = set(
		frappe.db.sql_list(
			"""select distinct sl.location from `tabWMS Item Slot` sl
			where sl.parenttype = 'WMS Item Profile' and sl.is_active = 1"""
		)
	)
	dock = (flt(wh.dock_x), flt(wh.dock_y)) if wh else (0.0, 0.0)
	length = flt(wh.aisle_length) if wh else 30.0
	back = bool(wh.back_cross_aisle) if wh else True
	for r in rows:
		r["items"] = held.get(r.name, {})
		r["slotted"] = r.name in slotted
		r["distance"] = walk_distance((flt(r.x), flt(r.y)), dock, length, back)
	return rows


def rules_for(warehouse: str) -> list[dict]:
	return [
		dict(r)
		for r in frappe.get_all(
			"WMS Putaway Rule",
			filters={"warehouse": warehouse, "enabled": 1},
			fields=[
				"name",
				"item_code",
				"item_group",
				"storage_class",
				"velocity_class",
				"expiry_within_days",
				"min_qty",
				"strategy",
				"target_zone",
				"target_location_type",
				"max_fill_percent",
				"allow_split",
			],
			order_by="priority asc, name asc",
		)
	]


def suggest(warehouse: str, item_code: str, qty: float, batch_no: str | None = None) -> dict:
	wh = wms_warehouse(warehouse)
	defaults = {
		"strategy": strategy(wh, "putaway_strategy", "Consolidate"),
		"max_fill_percent": setting_float("max_fill_percent", 95),
	}
	return suggest_putaway(
		flt(qty), item_facts(item_code, batch_no), location_facts(warehouse), rules_for(warehouse), defaults
	)


def create_tasks(
	warehouse: str,
	item_code: str,
	qty: float,
	batch_no: str | None,
	from_location: str,
	*,
	voucher: dict | None = None,
	received_on=None,
	priority: str = "Normal",
) -> list[str]:
	"""Putaway tasks for stock waiting at a location (normally the dock): one per suggested location, plus one
	without a suggestion for whatever didn't fit anywhere."""
	result = suggest(warehouse, item_code, qty, batch_no)
	names = [
		_task(
			warehouse,
			item_code,
			a["qty"],
			batch_no,
			from_location,
			a["location"],
			a["reason"],
			voucher,
			received_on,
			priority,
		)
		for a in result["allocations"]
	]
	if result["unplaced"] > EPS:
		names.append(
			_task(
				warehouse,
				item_code,
				result["unplaced"],
				batch_no,
				from_location,
				None,
				_("No location with room was found: choose one and scan it."),
				voucher,
				received_on,
				priority,
			)
		)
	publish("putaway", warehouse)
	return names


def _task(
	warehouse, item_code, qty, batch_no, from_location, suggested, why, voucher, received_on, priority
) -> str:
	voucher = voucher or {}
	doc = frappe.get_doc(
		{
			"doctype": "WMS Putaway Task",
			"warehouse": warehouse,
			"item_code": item_code,
			"batch_no": batch_no,
			"qty": flt(qty, 6),
			"from_location": from_location,
			"suggested_location": suggested,
			"suggestion": why[:500] if why else None,
			"priority": priority,
			"voucher_type": voucher.get("voucher_type"),
			"voucher_no": voucher.get("voucher_no"),
			"voucher_detail_no": voucher.get("voucher_detail_no"),
			"received_on": received_on or now_datetime(),
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc.name


def start(task_name: str) -> None:
	task = frappe.get_doc("WMS Putaway Task", task_name, for_update=True)
	if task.status == "Open":
		task.status = "In Progress"
		task.started_on = now_datetime()
		task.assigned_to = task.assigned_to or frappe.session.user
		task.flags.ignore_permissions = True
		task.save()


def complete(
	task_name: str,
	to_location: str,
	qty: float | None = None,
	override_reason: str | None = None,
	override_notes: str | None = None,
	handling_unit: str | None = None,
) -> str:
	"""Move the goods from the dock to `to_location`. A smaller quantity leaves the rest on a new task."""
	task = frappe.get_doc("WMS Putaway Task", task_name, for_update=True)
	if task.status not in OPEN:
		frappe.throw(_("Putaway task {0} is {1}.").format(task.name, _(task.status).lower()))
	qty = flt(qty) or flt(task.qty)
	if qty <= EPS or qty > flt(task.qty) + EPS:
		frappe.throw(_("Put away between 0 and {0}.").format(flt(task.qty)))
	to_location = (to_location or "").strip()
	loc = ledger.location_row(to_location)
	if not loc or loc.warehouse != task.warehouse:
		frappe.throw(_("{0} is not a location of warehouse {1}.").format(to_location, task.warehouse))
	if loc.location_type not in PUTAWAY_TYPES:
		frappe.throw(
			_("{0} is a {1} location: put stock away to storage, pick faces or bulk.").format(
				to_location, _(loc.location_type)
			)
		)
	if loc.status != "Active":
		frappe.throw(_("Location {0} is {1}.").format(to_location, _(loc.status).lower()))
	followed = to_location == task.suggested_location
	if task.suggested_location and not followed:
		if not setting_int("allow_putaway_override", 1):
			frappe.throw(_("Put it away to {0}, the suggested location.").format(task.suggested_location))
		if not override_reason:
			frappe.throw(
				_("Say why it isn't going to {0}.").format(task.suggested_location), title=_("Reason Needed")
			)
	_check_room(task, to_location, qty)
	ledger.move(
		task.from_location,
		to_location,
		task.item_code,
		qty,
		task.batch_no,
		movement="Putaway",
		reference=("WMS Putaway Task", task.name),
	)
	if qty < flt(task.qty) - EPS:
		rest = frappe.copy_doc(task)
		rest.update(
			{"qty": flt(task.qty) - qty, "status": "Open", "split_from": task.name, "started_on": None}
		)
		rest.flags.ignore_permissions = True
		rest.insert()
	now = now_datetime()
	task.update(
		{
			"status": "Done",
			"qty": qty,
			"to_location": to_location,
			"completed_qty": qty,
			"followed_suggestion": 1 if followed else 0,
			"override_reason": None if followed else override_reason,
			"override_notes": override_notes,
			"handling_unit": handling_unit or task.handling_unit,
			"completed_by": frappe.session.user,
			"completed_on": now,
			"started_on": task.started_on or now,
			"dock_to_stock_minutes": minutes_between(get_datetime(task.received_on), now)
			if task.received_on
			else 0,
		}
	)
	task.flags.ignore_permissions = True
	task.save()
	_seen_at(to_location)
	publish("putaway", task.warehouse)
	return task.name


def _check_room(task, to_location: str, qty: float) -> None:
	"""Record an exception (without stopping the operator, who can see the shelf) when the goods won't fit."""
	facts = location_facts(task.warehouse, [to_location])
	if not facts:
		return
	room = room_for(facts[0], item_facts(task.item_code, task.batch_no), 100.0, PUTAWAY_TYPES)
	if room + EPS < qty:
		from ware_flow.utils.issues import raise_issue

		raise_issue(
			"Over Capacity",
			task.warehouse,
			location=to_location,
			item_code=task.item_code,
			batch_no=task.batch_no,
			qty=qty - max(room, 0),
			reference=("WMS Putaway Task", task.name),
			description=_("Put away {0} where WareFlow expected room for {1}.").format(qty, max(room, 0)),
			notify=False,
		)


def cancel(task_name: str) -> None:
	task = frappe.get_doc("WMS Putaway Task", task_name, for_update=True)
	if task.status not in OPEN:
		frappe.throw(_("Only open tasks can be cancelled."))
	task.status = "Cancelled"
	task.flags.ignore_permissions = True
	task.save()
	publish("putaway", task.warehouse)


def queue(warehouse: str, user: str | None = None, limit: int = 50) -> list[dict]:
	"""Open putaway tasks for an operator: urgent first, then near where they last scanned and oldest."""
	tasks = frappe.get_all(
		"WMS Putaway Task",
		filters={"warehouse": warehouse, "status": ("in", OPEN)},
		fields=[
			"name",
			"item_code",
			"item_name",
			"batch_no",
			"qty",
			"stock_uom",
			"from_location",
			"suggested_location",
			"suggestion",
			"priority",
			"status",
			"assigned_to",
			"creation",
		],
		order_by="creation asc",
		limit=500,
	)
	user = user or frappe.session.user
	tasks = [t for t in tasks if not t.assigned_to or t.assigned_to == user]
	here = _operator_xy(user)
	for t in tasks:
		loc = ledger.location_row(t.suggested_location or t.from_location)
		t["xy"] = (flt(loc.x), flt(loc.y)) if loc else None
		t["created"] = t.creation
	ranked = rank_tasks(tasks, here=here, now=now_datetime())
	for t in ranked:
		t.pop("xy", None)
		t.pop("created", None)
	return ranked[:limit]


def _operator_xy(user: str):
	location = frappe.db.get_value("WMS Operator", user, "last_location")
	loc = ledger.location_row(location) if location else None
	return (flt(loc.x), flt(loc.y)) if loc else None


def _seen_at(location: str) -> None:
	if frappe.db.exists("WMS Operator", frappe.session.user):
		frappe.db.set_value(
			"WMS Operator", frappe.session.user, "last_location", location, update_modified=False
		)
