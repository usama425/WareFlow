"""Exceptions: short picks, damage, wrong items, stock that isn't where it should be. Each one is recorded and can
start its follow-up straight away: a count of the location, or a move of the goods to quarantine."""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from ware_flow.utils.notify import notify as desk_notify
from ware_flow.utils.notify import publish, users_with_roles
from ware_flow.utils.settings import wms_warehouse


def raise_issue(
	exception_type: str,
	warehouse: str,
	*,
	location: str | None = None,
	item_code: str | None = None,
	batch_no: str | None = None,
	qty: float | None = None,
	description: str | None = None,
	reference: tuple | None = None,
	count: bool = False,
	quarantine: bool = False,
	notify: bool = True,
) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "WMS Exception",
			"exception_type": exception_type,
			"warehouse": warehouse,
			"location": location,
			"item_code": item_code,
			"batch_no": batch_no,
			"qty": flt(qty) or None,
			"description": description,
			"reference_type": reference[0] if reference else None,
			"reference_name": reference[1] if reference else None,
			"reported_by": frappe.session.user,
			"reported_on": now_datetime(),
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	if count and location:
		doc.db_set("cycle_count", _follow_up(lambda: _count(warehouse, location, doc.name)))
	if quarantine and location and item_code and flt(qty) > 0:
		doc.db_set(
			"move_task",
			_follow_up(
				lambda: _quarantine(warehouse, location, item_code, batch_no, qty, description, doc.name)
			),
		)
	if doc.cycle_count or doc.move_task:
		doc.db_set("status", "In Progress")
	if notify:
		from ware_flow.utils import emails

		emails.exception(doc)
		desk_notify(
			users_with_roles(),
			_("{0} at {1}").format(_(exception_type), location or warehouse),
			description,
			"WMS Exception",
			doc.name,
		)
	publish("exception", warehouse)
	return doc.name


def _follow_up(fn):
	"""Start a follow-up (a count, a quarantine move). It is best effort: if it can't be started (the location
	is already being counted, say), the exception is still recorded and the action that raised it goes on."""
	frappe.db.savepoint("wms_follow_up")
	try:
		return fn()
	except frappe.ValidationError:
		frappe.db.rollback(save_point="wms_follow_up")
		frappe.clear_last_message()
		return None


def _count(warehouse: str, location: str, exception: str) -> str:
	from ware_flow.utils import counting

	return counting.create(warehouse, "Exception", locations=[location], exception=exception)


def _quarantine(warehouse, location, item_code, batch_no, qty, description, exception) -> str | None:
	wh = wms_warehouse(warehouse)
	if not (wh and wh.quarantine_location and wh.quarantine_location != location):
		return None
	from ware_flow.utils import replenishment

	return replenishment.create_move(
		warehouse,
		item_code,
		qty,
		location,
		wh.quarantine_location,
		batch_no=batch_no,
		task_type="Quarantine",
		reason=description,
		exception=exception,
		priority="High",
	)


def resolve(name: str, resolution: str, notes: str | None = None) -> None:
	doc = frappe.get_doc("WMS Exception", name)
	doc.check_permission("write")
	doc.update(
		{
			"status": "Resolved" if resolution != "No Action Needed" else "Dismissed",
			"resolution": resolution,
			"resolution_notes": notes,
			"resolved_by": frappe.session.user,
			"resolved_on": now_datetime(),
		}
	)
	doc.save()
	publish("exception", doc.warehouse)
