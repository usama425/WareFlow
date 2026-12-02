"""Cycle counts: plan the locations, freeze them, count (blind if wanted), recount lines outside the tolerance,
and post the differences as an ERPNext Stock Reconciliation that WareFlow applies location by location."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

from ware_flow.utils import erpnext as erp
from ware_flow.utils import ledger
from ware_flow.utils.calculations import EPS, STORAGE_TYPES, accuracy, count_variance, due_locations
from ware_flow.utils.notify import publish
from ware_flow.utils.settings import company_of, setting_float, setting_int

OPEN = ("Draft", "In Progress", "Recount", "Pending Approval")


def target_locations(
	warehouse: str, count_type: str, zone=None, item_code=None, velocity_class=None, locations=None
) -> list[str]:
	if count_type in ("Locations", "Exception"):
		return [loc for loc in (locations or []) if loc]
	filters = {"warehouse": warehouse, "location_type": ("in", STORAGE_TYPES), "status": ("!=", "Blocked")}
	if count_type == "Zone":
		filters["zone"] = zone
	elif count_type == "Velocity Class":
		filters["velocity_class"] = velocity_class
	elif count_type == "Item":
		return frappe.get_all(
			"WMS Location Stock",
			filters={"warehouse": warehouse, "item_code": item_code},
			pluck="location",
			distinct=True,
		)
	return frappe.get_all(
		"WMS Location", filters=filters, pluck="name", order_by="pick_sequence asc, name asc"
	)


def lines_for(locations: list[str]) -> list[dict]:
	"""A line for each item and batch expected in each location, and an empty line for an empty location."""
	lines = []
	for location in locations:
		rows = frappe.get_all(
			"WMS Location Stock",
			filters={"location": location, "qty": (">", 0)},
			fields=["item_code", "item_name", "batch_no", "qty"],
			order_by="item_code asc, batch_no asc",
		)
		if not rows:
			lines.append({"location": location, "system_qty": 0, "status": "Pending"})
		for r in rows:
			lines.append(
				{
					"location": location,
					"item_code": r.item_code,
					"item_name": r.item_name,
					"batch_no": r.batch_no,
					"system_qty": flt(r.qty),
					"status": "Pending",
				}
			)
	return lines


def create(
	warehouse: str,
	count_type: str = "Locations",
	*,
	locations=None,
	zone=None,
	item_code=None,
	velocity_class=None,
	scheduled_date=None,
	blind=None,
	exception=None,
	assigned_to=None,
) -> str:
	names = target_locations(warehouse, count_type, zone, item_code, velocity_class, locations)
	if not names:
		frappe.throw(_("No locations to count."))
	busy = set(
		frappe.db.sql_list(
			"""select distinct l.location from `tabWMS Count Line` l join `tabWMS Cycle Count` c on c.name = l.parent
			where c.status in %s and l.location in %s""",
			(OPEN, tuple(names)),
		)
	)
	names = [n for n in names if n not in busy]
	if not names:
		frappe.throw(_("Those locations are already being counted."))
	doc = frappe.get_doc(
		{
			"doctype": "WMS Cycle Count",
			"warehouse": warehouse,
			"count_type": count_type,
			"zone": zone,
			"item_code": item_code,
			"velocity_class": velocity_class,
			"scheduled_date": scheduled_date or nowdate(),
			"blind_count": setting_int("blind_counts", 1) if blind is None else cint(blind),
			"exception": exception,
			"assigned_to": assigned_to,
			"lines": lines_for(names),
		}
	)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.insert()
	publish("count", warehouse)
	return doc.name


def start(name: str) -> None:
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status != "Draft":
		frappe.throw(_("Count {0} is {1}.").format(doc.name, _(doc.status).lower()))
	locations = sorted({line.location for line in doc.lines})
	doc.set("lines", lines_for(locations))
	for location in locations:
		if frappe.db.get_value("WMS Location", location, "status") == "Active":
			frappe.db.set_value("WMS Location", location, "status", "Counting", update_modified=False)
	doc.update(
		{
			"status": "In Progress",
			"started_on": now_datetime(),
			"assigned_to": doc.assigned_to or frappe.session.user,
		}
	)
	_summary(doc)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	publish("count", doc.warehouse)


def record(name: str, location: str, rows: list[dict]) -> dict:
	"""What a counter found in a location: [{"item_code", "batch_no", "qty"}]. Expected lines not mentioned were
	not found (0); items not expected are added as new lines."""
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status not in ("In Progress", "Recount"):
		frappe.throw(_("Count {0} isn't being counted.").format(doc.name))
	here = [line for line in doc.lines if line.location == location]
	if not here:
		frappe.throw(_("{0} isn't part of count {1}.").format(location, doc.name))
	found: dict = {}
	for r in rows or []:
		if not r.get("item_code"):
			continue
		key = (r["item_code"], r.get("batch_no") or None)
		found[key] = found.get(key, 0) + flt(r.get("qty"))
	recount = doc.status == "Recount"
	now = now_datetime()
	for line in here:
		if not line.item_code:
			continue
		key = (line.item_code, line.batch_no or None)
		if recount and line.status != "Recount":
			# counted within tolerance the first time: a second scan of it changes nothing
			found.pop(key, None)
			continue
		qty = found.pop(key, 0.0)
		if recount:
			line.recount_qty = qty
			line.recounted = 1
		else:
			line.counted_qty = qty
		line.status = "Counted"
		line.counted_by, line.counted_at = frappe.session.user, now
	for line in here:
		if not line.item_code and not recount:
			line.status = "Counted"
			line.counted_qty = 0
			line.counted_by, line.counted_at = frappe.session.user, now
	for (item_code, batch_no), qty in found.items():
		if qty <= EPS:
			continue
		doc.append(
			"lines",
			{
				"location": location,
				"item_code": item_code,
				"item_name": frappe.get_cached_value("Item", item_code, "item_name"),
				"batch_no": batch_no,
				"system_qty": 0,
				"counted_qty": qty,
				"recount_qty": qty if recount else 0,
				"recounted": 1 if recount else 0,
				"status": "Counted",
				"found_in_count": 1,
				"counted_by": frappe.session.user,
				"counted_at": now,
			},
		)
	_summary(doc)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	return {"pending": sum(1 for line in doc.lines if line.status in ("Pending", "Recount"))}


def final_qty(line) -> float:
	"""What a line was counted at: the recount when there was one."""
	return flt(line.recount_qty) if cint(line.recounted) else flt(line.counted_qty)


def _evaluate(doc) -> list:
	"""Each counted line's variance and whether it is within tolerance (lines not counted yet are left out)."""
	tol_pct, tol_value = (
		setting_float("count_tolerance_percent", 2),
		setting_float("count_tolerance_value", 50),
	)
	out = []
	for line in doc.lines:
		if not line.item_code or line.status == "Pending":
			line.variance = 0
			line.variance_value = 0
			continue
		final = final_qty(line)
		line.valuation_rate = line.valuation_rate or erp.valuation_rate(line.item_code, doc.warehouse)
		result = count_variance(flt(line.system_qty), final, flt(line.valuation_rate), tol_pct, tol_value)
		line.variance = result["variance"]
		line.variance_value = result["value"]
		out.append((line, result))
	return out


def _summary(doc) -> None:
	results = _evaluate(doc)
	doc.total_lines = len(doc.lines)
	doc.counted_lines = sum(1 for line in doc.lines if line.status in ("Counted", "Accepted"))
	doc.variance_lines = sum(1 for _line, r in results if abs(r["variance"]) > EPS)
	doc.variance_qty = sum(r["variance"] for _line, r in results)
	doc.variance_value = sum(r["value"] for _line, r in results)
	doc.absolute_variance_value = sum(abs(r["value"]) for _line, r in results)
	doc.accuracy = accuracy(
		[
			{"counted": line.status in ("Counted", "Accepted"), "within_tolerance": r["within_tolerance"]}
			for line, r in results
		]
	)


def complete(name: str) -> str:
	"""Counting is done: lines outside the tolerance are recounted once; then the count is posted (when every
	line is within tolerance and that is allowed) or waits for approval."""
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status not in ("In Progress", "Recount"):
		frappe.throw(_("Count {0} isn't being counted.").format(doc.name))
	pending = [line for line in doc.lines if line.status in ("Pending", "Recount")]
	if pending:
		frappe.throw(
			_("{0} line(s) still to count, starting at {1}.").format(len(pending), pending[0].location)
		)
	results = _evaluate(doc)
	outside = [line for line, r in results if not r["within_tolerance"]]
	if outside and doc.status == "In Progress" and setting_int("recount_on_variance", 1):
		for line in outside:
			line.status = "Recount"
		doc.status = "Recount"
		_summary(doc)
		doc.flags.ignore_permissions = doc.flags.wms_engine = True
		doc.save()
		publish("count", doc.warehouse)
		return doc.status
	doc.counted_on = now_datetime()
	_summary(doc)
	doc.status = "Pending Approval"
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	if not outside and (setting_int("auto_post_counts", 1) or not doc.variance_lines):
		post(doc.name, approver=None)
		return frappe.db.get_value("WMS Cycle Count", doc.name, "status")
	from ware_flow.utils import emails

	emails.count_approval(doc)
	publish("count", doc.warehouse)
	return doc.status


def post(name: str, approver: str | None = "session") -> str | None:
	"""Post the variances: one ERPNext Stock Reconciliation for the warehouse, then WareFlow adjusts each
	location (see apply_posted). A count without variances just finishes."""
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status != "Pending Approval":
		frappe.throw(_("Count {0} is {1}.").format(doc.name, _(doc.status).lower()))
	results = _evaluate(doc)
	by_item: dict = {}
	for line, r in results:
		if abs(r["variance"]) > EPS:
			key = (line.item_code, line.batch_no or None)
			entry = by_item.setdefault(key, {"variance": 0.0, "rate": flt(line.valuation_rate)})
			entry["variance"] += r["variance"]
	rows = []
	for (item_code, batch_no), entry in sorted(by_item.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
		if abs(entry["variance"]) <= EPS:
			continue
		current = erp.erpnext_stock(doc.warehouse, item_code)
		now_qty = (
			flt(current.get(batch_no))
			if batch_no in current
			else flt(sum(current.values()))
			if not batch_no
			else 0.0
		)
		rows.append(
			{
				"item_code": item_code,
				"warehouse": doc.warehouse,
				"batch_no": batch_no,
				"qty": now_qty + entry["variance"],
				"valuation_rate": entry["rate"] or erp.valuation_rate(item_code, doc.warehouse),
			}
		)
	doc.update({"approved_by": frappe.session.user if approver else None, "approved_on": now_datetime()})
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	if rows:
		erp.make_stock_reconciliation(company_of(doc.warehouse), rows, doc.name)
	else:
		apply_posted(doc.name, None)
	return frappe.db.get_value("WMS Cycle Count", doc.name, "stock_reconciliation")


def apply_posted(name: str, sr) -> None:
	"""Called when the count's Stock Reconciliation is submitted (or straight away without variances): adjust
	each counted location, unfreeze the locations and finish the count."""
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status == "Posted":
		return
	for line, r in _evaluate(doc):
		if abs(r["variance"]) > EPS and line.status != "Accepted":
			ledger.post(
				line.location,
				line.item_code,
				r["variance"],
				line.batch_no,
				movement="Count",
				reference=("WMS Cycle Count", doc.name),
				allow_negative=True,
				voucher={"voucher_type": "Stock Reconciliation", "voucher_no": sr.name} if sr else None,
			)
		line.status = "Accepted"
	for line in doc.lines:
		line.status = "Accepted"
	_unfreeze(doc, counted=True)
	doc.update({"status": "Posted", "stock_reconciliation": sr.name if sr else None})
	_summary(doc)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	if doc.exception:
		frappe.db.set_value(
			"WMS Exception",
			doc.exception,
			{
				"status": "Resolved",
				"resolution": "Recounted",
				"resolved_by": frappe.session.user,
				"resolved_on": now_datetime(),
			},
		)
	publish("count", doc.warehouse)


def reverse_posted(name: str, sr) -> None:
	"""The count's Stock Reconciliation was cancelled: undo the location adjustments; the count waits for
	approval again."""
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	for e in frappe.get_all(
		"WMS Stock Ledger",
		filters={
			"reference_type": "WMS Cycle Count",
			"reference_name": name,
			"movement": "Count",
			"is_reversed": 0,
		},
		fields=["name", "location", "item_code", "batch_no", "qty_change"],
	):
		ledger.post(
			e.location,
			e.item_code,
			-flt(e.qty_change),
			e.batch_no,
			movement="Reversal",
			reference=("WMS Cycle Count", name),
			reversal_of=e.name,
			allow_negative=True,
		)
		frappe.db.set_value("WMS Stock Ledger", e.name, "is_reversed", 1, update_modified=False)
	for line in doc.lines:
		line.status = "Counted"
	doc.update(
		{"status": "Pending Approval", "stock_reconciliation": None, "approved_by": None, "approved_on": None}
	)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()


def cancel(name: str) -> None:
	doc = frappe.get_doc("WMS Cycle Count", name, for_update=True)
	if doc.status not in OPEN:
		frappe.throw(_("Count {0} is {1}.").format(doc.name, _(doc.status).lower()))
	_unfreeze(doc)
	doc.status = "Cancelled"
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	publish("count", doc.warehouse)


def _unfreeze(doc, counted: bool = False) -> None:
	for location in sorted({line.location for line in doc.lines}):
		values = {"last_counted_on": nowdate()} if counted else {}
		if frappe.db.get_value("WMS Location", location, "status") == "Counting":
			values["status"] = "Active"
		if values:
			frappe.db.set_value("WMS Location", location, values, update_modified=False)


def plan_due(warehouse: str) -> str | None:
	"""Tonight's count for a warehouse: the locations most overdue for their velocity class. Nothing new is
	planned while an earlier planned count hasn't been started."""
	if frappe.db.exists(
		"WMS Cycle Count", {"warehouse": warehouse, "count_type": "Locations", "status": "Draft"}
	):
		return None
	frequency = {
		"A": setting_int("count_a_days", 30),
		"B": setting_int("count_b_days", 90),
		"C": setting_int("count_c_days", 180),
	}
	busy = set(
		frappe.db.sql_list(
			"""select distinct l.location from `tabWMS Count Line` l join `tabWMS Cycle Count` c on c.name = l.parent
			where c.status in %s and c.warehouse = %s""",
			(OPEN, warehouse),
		)
	)
	rows = [
		r
		for r in frappe.get_all(
			"WMS Location",
			filters={"warehouse": warehouse, "location_type": ("in", STORAGE_TYPES), "status": "Active"},
			fields=["name", "velocity_class", "last_counted_on"],
		)
		if r.name not in busy
	]
	due = due_locations(rows, getdate(nowdate()), frequency, setting_int("locations_per_count", 25))
	if not due:
		return None
	return create(
		warehouse, "Locations", locations=[r["name"] for r in due], scheduled_date=add_days(nowdate(), 0)
	)
