"""Moves inside a warehouse, and replenishing pick faces from reserve stock."""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime, nowdate

from ware_flow.utils import ledger
from ware_flow.utils.calculations import EPS, allocate, replenish_qty
from ware_flow.utils.notify import publish
from ware_flow.utils.settings import setting_int

OPEN = ("Open", "In Progress")
MOVEMENT = {"Replenishment": "Replenishment", "Quarantine": "Move", "Consolidation": "Move", "Move": "Move"}


def create_move(
	warehouse: str,
	item_code: str,
	qty: float,
	from_location: str,
	to_location: str,
	*,
	batch_no=None,
	task_type: str = "Move",
	reason: str | None = None,
	exception: str | None = None,
	priority: str = "Normal",
	system: bool = True,
) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "WMS Move Task",
			"task_type": task_type,
			"warehouse": warehouse,
			"item_code": item_code,
			"batch_no": batch_no,
			"qty": flt(qty, 6),
			"from_location": from_location,
			"to_location": to_location,
			"reason": reason,
			"exception": exception,
			"priority": priority,
			"created_by_system": 1 if system else 0,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	publish("move", warehouse)
	return doc.name


def complete_move(task_name: str, qty: float | None = None, to_location: str | None = None) -> str:
	task = frappe.get_doc("WMS Move Task", task_name, for_update=True)
	if task.status not in OPEN:
		frappe.throw(_("Move task {0} is {1}.").format(task.name, _(task.status).lower()))
	qty = flt(qty) or flt(task.qty)
	if qty <= EPS or qty > flt(task.qty) + EPS:
		frappe.throw(_("Move between 0 and {0}.").format(flt(task.qty)))
	to_location = to_location or task.to_location
	ledger.move(
		task.from_location,
		to_location,
		task.item_code,
		qty,
		task.batch_no,
		movement=MOVEMENT.get(task.task_type, "Move"),
		reference=("WMS Move Task", task.name),
		remarks=task.reason,
	)
	if qty < flt(task.qty) - EPS:
		rest = frappe.copy_doc(task)
		rest.update({"qty": flt(task.qty) - qty, "status": "Open"})
		rest.flags.ignore_permissions = True
		rest.insert()
	task.update(
		{
			"status": "Done",
			"qty": qty,
			"moved_qty": qty,
			"to_location": to_location,
			"completed_by": frappe.session.user,
			"completed_on": now_datetime(),
		}
	)
	task.flags.ignore_permissions = True
	task.save()
	if task.exception and frappe.db.get_value("WMS Exception", task.exception, "status") in (
		"Open",
		"In Progress",
	):
		frappe.db.set_value(
			"WMS Exception",
			task.exception,
			{
				"status": "Resolved",
				"resolution": "Moved to Quarantine",
				"resolved_by": frappe.session.user,
				"resolved_on": now_datetime(),
			},
		)
	publish("move", task.warehouse)
	return task.name


def move_now(
	warehouse: str,
	from_location: str,
	to_location: str,
	item_code: str,
	qty: float,
	batch_no=None,
	reason: str | None = None,
) -> str:
	"""An operator moved goods on their own initiative: record it as a finished move task."""
	name = create_move(
		warehouse, item_code, qty, from_location, to_location, batch_no=batch_no, reason=reason, system=False
	)
	return complete_move(name)


def cancel_move(task_name: str) -> None:
	task = frappe.get_doc("WMS Move Task", task_name, for_update=True)
	if task.status not in OPEN:
		frappe.throw(_("Only open tasks can be cancelled."))
	task.status = "Cancelled"
	task.flags.ignore_permissions = True
	task.save()


def check_slot(location: str, item_code: str) -> list[str]:
	"""Replenish a pick face that is at or below its minimum, from reserve stock (earliest expiry first)."""
	if not setting_int("auto_replenish", 1):
		return []
	slot = frappe.db.get_value(
		"WMS Item Slot",
		{"parent": item_code, "parenttype": "WMS Item Profile", "location": location, "is_active": 1},
		["min_qty", "max_qty"],
		as_dict=True,
	)
	if not slot or not flt(slot.max_qty):
		return []
	loc = ledger.location_row(location)
	if not loc or loc.status != "Active":
		return []
	on_hand = flt(
		frappe.db.sql(
			"select sum(qty) from `tabWMS Location Stock` where location = %s and item_code = %s",
			(location, item_code),
		)[0][0]
	)
	pending = flt(
		frappe.db.sql(
			"""select sum(qty) from `tabWMS Move Task` where to_location = %s and item_code = %s
			and task_type = 'Replenishment' and status in ('Open', 'In Progress')""",
			(location, item_code),
		)[0][0]
	)
	case_qty = flt(frappe.db.get_value("WMS Item Profile", item_code, "case_qty"))
	need = replenish_qty(on_hand, pending, flt(slot.min_qty), flt(slot.max_qty), case_qty)
	if need <= EPS:
		return []
	rows = [
		r
		for r in ledger.stock_rows(loc.warehouse, item_code)
		if r.location != location and r.status == "Active" and r.location_type in ("Storage", "Bulk")
	]
	candidates = [
		{
			"key": r.name,
			"available": flt(r.qty) - flt(r.reserved_qty),
			"expiry_date": r.expiry_date,
			"first_in_on": r.first_in_on,
			"location_type": r.location_type,
			"pick_sequence": r.pick_sequence,
		}
		for r in rows
	]
	picks, _short = allocate(need, candidates, "FEFO", nowdate())
	by_key = {r.name: r for r in rows}
	return [
		create_move(
			loc.warehouse,
			item_code,
			q,
			by_key[key].location,
			location,
			batch_no=by_key[key].batch_no,
			task_type="Replenishment",
			reason=_("Pick face below {0}").format(flt(slot.min_qty)),
			priority="High",
		)
		for key, q in picks
	]


def check_warehouse(warehouse: str) -> int:
	slots = frappe.db.sql(
		"""select s.parent as item_code, s.location from `tabWMS Item Slot` s
		join `tabWMS Location` l on l.name = s.location
		where s.parenttype = 'WMS Item Profile' and s.is_active = 1 and l.warehouse = %s""",
		warehouse,
		as_dict=True,
	)
	created = 0
	for s in slots:
		created += len(check_slot(s.location, s.item_code))
	return created
