"""Endpoints for WareFlow's pages (handheld scanner, pack station, wave planner, warehouse map, control tower) and
for the buttons on its forms. Every endpoint checks the user's role and warehouse."""

import json
import time

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, now_datetime, nowdate, strip_html

from ware_flow.utils import counting, layout, ledger, packing, picking, putaway, replenishment, scanning
from ware_flow.utils.issues import raise_issue
from ware_flow.utils.issues import resolve as resolve_issue
from ware_flow.utils.permissions import (
	CONTROLLER,
	MANAGER,
	OPERATOR,
	SUPERVISOR,
	can_access_warehouse,
	has_any_role,
	operator_flags,
	require_role,
	require_task,
	require_warehouse_access,
)
from ware_flow.utils.settings import setting, setting_int, wms_warehouse

STAFF = (MANAGER, SUPERVISOR, OPERATOR, CONTROLLER, "Stock Manager")


def _rows(value) -> list:
	return json.loads(value) if isinstance(value, str) else list(value or [])


def _staff():
	if not has_any_role(*STAFF):
		frappe.throw(_("WareFlow is for warehouse staff."), frappe.PermissionError)


def _handheld(
	mode: str,
	raw: str | None,
	warehouse: str | None,
	fn,
	reference: tuple | None = None,
	source: str | None = None,
) -> dict:
	"""Run a handheld action. On an error its work is rolled back, the scan is still logged and the operator gets
	the message on screen instead of an error dialog."""
	started = time.monotonic()
	frappe.db.savepoint("wms_handheld")
	try:
		out = fn() or {}
		scanning.log(
			raw,
			mode,
			"OK",
			out.get("scan"),
			None,
			reference,
			warehouse,
			int((time.monotonic() - started) * 1000),
			source,
		)
	except (frappe.ValidationError, frappe.PermissionError) as e:
		# undo only this action (a savepoint), keep the request alive for the scan log
		frappe.db.rollback(save_point="wms_handheld")
		frappe.clear_messages()
		message = strip_html(str(e)) or _("That didn't work.")
		scanning.log(
			raw,
			mode,
			"Error",
			None,
			message,
			reference,
			warehouse,
			int((time.monotonic() - started) * 1000),
			source,
		)
		return {"ok": False, "message": message}
	else:
		return {"ok": True, **out}


def _location_scan(raw: str, warehouse: str) -> dict:
	found = scanning.resolve(raw, warehouse)
	if found["kind"] != "Location":
		frappe.throw(_("Scan a location barcode."), title=_("Not a Location"))
	if found.get("other_warehouse"):
		frappe.throw(_("{0} is in another warehouse.").format(found["value"]))
	return found


def _item_scan(raw: str | None, expected: str | None = None) -> dict:
	if not raw:
		if setting_int("require_item_scan", 1) and expected:
			frappe.throw(_("Scan the item."), title=_("Item Scan Needed"))
		return {}
	found = scanning.resolve(raw)
	if not found.get("item_code"):
		frappe.throw(_("{0} isn't an item barcode.").format(raw), title=_("Not an Item"))
	if expected and found["item_code"] != expected:
		frappe.throw(
			_("That is {0}; the task is for {1}.").format(found["item_code"], expected), title=_("Wrong Item")
		)
	return found


# ---------------------------------------------------------------- handheld: start and lookup
@frappe.whitelist()
def boot() -> dict:
	_staff()
	names = [
		w
		for w in frappe.get_all("WMS Warehouse", filters={"enabled": 1}, pluck="name", order_by="name")
		if can_access_warehouse(w)
	]
	default = setting("default_warehouse")
	return {
		"warehouses": names,
		"warehouse": default if default in names else (names[0] if names else None),
		"flags": operator_flags(),
		"scan_sound": setting_int("scan_sound", 1),
		"require_location_scan": setting_int("require_location_scan", 1),
		"require_item_scan": setting_int("require_item_scan", 1),
		"blind": setting_int("blind_counts", 1),
		"overrides": [
			"Suggested Location Full",
			"Suggested Location Blocked",
			"Closer Location",
			"Item Already There",
			"Other",
		],
		"shorts": ["Location Empty", "Not Enough", "Damaged", "Wrong Item", "Other"],
	}


@frappe.whitelist()
def scan(raw: str, warehouse: str | None = None, source: str | None = None) -> dict:
	"""What a barcode is, and what is there: a location's contents, an item's locations, a tote's contents."""
	_staff()

	def run():
		found = scanning.resolve(raw, warehouse)
		return {"scan": found, "detail": _detail(found, warehouse)}

	return _handheld("Lookup", raw, warehouse, run, source=source)


def _detail(found: dict, warehouse: str | None) -> dict:
	kind = found["kind"]
	if kind == "Location":
		if not can_access_warehouse(found["warehouse"]):
			frappe.throw(
				_("You don't work in warehouse {0}.").format(found["warehouse"]), frappe.PermissionError
			)
		return {
			"contents": frappe.get_all(
				"WMS Location Stock",
				filters={"location": found["value"]},
				fields=["item_code", "item_name", "batch_no", "expiry_date", "qty", "reserved_qty"],
				order_by="item_code",
			)
		}
	if found.get("item_code"):
		filters = {"item_code": found["item_code"]}
		if warehouse:
			require_warehouse_access(warehouse)
			filters["warehouse"] = warehouse
		return {
			"item_name": frappe.get_cached_value("Item", found["item_code"], "item_name"),
			"locations": frappe.get_all(
				"WMS Location Stock",
				filters=filters,
				fields=["location", "batch_no", "expiry_date", "qty", "reserved_qty", "available_qty"],
				order_by="expiry_date asc, location asc",
				limit=50,
			),
		}
	if kind == "Handling Unit":
		hu = frappe.get_doc("WMS Handling Unit", found["value"])
		return {
			"handling_unit": {
				"type": hu.hu_type,
				"status": hu.status,
				"location": hu.current_location,
				"sales_order": hu.sales_order,
				"items": [
					{
						"item_code": i.item_code,
						"batch_no": i.batch_no,
						"qty": i.qty,
						"sales_order": i.sales_order,
					}
					for i in hu.items
				],
			}
		}
	return {}


# ---------------------------------------------------------------- handheld: putaway
@frappe.whitelist()
def putaway_queue(warehouse: str) -> list:
	require_warehouse_access(warehouse)
	return putaway.queue(warehouse)


@frappe.whitelist()
def putaway_confirm(
	task: str,
	location: str,
	qty: float | None = None,
	override_reason: str | None = None,
	notes: str | None = None,
	item_scan: str | None = None,
	source: str | None = None,
) -> dict:
	warehouse = frappe.db.get_value("WMS Putaway Task", task, "warehouse")
	require_warehouse_access(warehouse)
	require_task("putaway")

	def run():
		found = _location_scan(location, warehouse)
		item = frappe.db.get_value("WMS Putaway Task", task, "item_code")
		_item_scan(item_scan, item)
		# the quantity on the screen is in stock units (the item scan only confirms the goods)
		amount = flt(qty) or None
		putaway.complete(task, found["value"], amount, override_reason, notes)
		return {"scan": found, "queue": putaway.queue(warehouse)[:20]}

	return _handheld("Putaway", location, warehouse, run, ("WMS Putaway Task", task), source)


@frappe.whitelist()
def complete_putaway(
	task: str,
	location: str,
	qty: float | None = None,
	override_reason: str | None = None,
	notes: str | None = None,
) -> str:
	"""The Complete button on the putaway task form."""
	doc = frappe.get_doc("WMS Putaway Task", task)
	doc.check_permission("write")
	return putaway.complete(task, location, qty, override_reason, notes)


@frappe.whitelist()
def suggest_putaway(warehouse: str, item_code: str, qty: float, batch_no: str | None = None) -> dict:
	require_warehouse_access(warehouse)
	return putaway.suggest(warehouse, item_code, flt(qty), batch_no)


# ---------------------------------------------------------------- handheld: picking
@frappe.whitelist()
def my_waves(warehouse: str) -> list:
	require_warehouse_access(warehouse)
	user = frappe.session.user
	waves = frappe.db.sql(
		"""select w.name, w.status, w.priority, w.planned_date, w.progress, w.assigned_to, w.estimated_minutes,
			(select count(*) from `tabWMS Pick Line` l where l.parent = w.name and l.status = 'Open') as open_lines
		from `tabWMS Pick Wave` w
		where w.warehouse = %s and w.status in ('Released', 'Picking', 'Packing') and (ifnull(w.assigned_to, '') in ('', %s))
		order by field(w.priority, 'Urgent', 'High', 'Normal', 'Low'), w.released_on asc""",
		(warehouse, user),
		as_dict=True,
	)
	return [w for w in waves if cint(w.open_lines)]


@frappe.whitelist()
def wave_next(wave: str) -> dict:
	warehouse = frappe.db.get_value("WMS Pick Wave", wave, "warehouse")
	require_warehouse_access(warehouse)
	line = picking.next_line(wave)
	progress = frappe.db.get_value(
		"WMS Pick Wave", wave, ["progress", "picked_lines", "total_lines", "status"], as_dict=True
	)
	if line:
		line[0]["barcodes"] = scanning.item_barcodes(line[0].item_code)
	return {"line": line[0] if line else None, "progress": progress}


@frappe.whitelist()
def pick_confirm(
	wave: str,
	line: str,
	location: str,
	qty: float,
	item_scan: str | None = None,
	tote: str | None = None,
	source: str | None = None,
) -> dict:
	warehouse = frappe.db.get_value("WMS Pick Wave", wave, "warehouse")
	require_warehouse_access(warehouse)
	require_task("pick")

	def run():
		found = (
			_location_scan(location, warehouse) if location or setting_int("require_location_scan", 1) else {}
		)
		expected = frappe.db.get_value("WMS Pick Line", line, "item_code")
		scanned = _item_scan(item_scan, expected)
		tote_name = None
		if tote:
			hu = scanning.resolve(tote)
			if hu["kind"] != "Handling Unit":
				frappe.throw(_("Scan a tote."), title=_("Not a Tote"))
			tote_name = hu["value"]
		result = picking.confirm_pick(
			wave,
			line,
			flt(qty),
			location=found.get("value"),
			item_code=scanned.get("item_code"),
			batch_no=scanned.get("batch_no"),
			tote=tote_name,
		)
		if result.get("next"):
			result["next"]["barcodes"] = scanning.item_barcodes(result["next"].item_code)
		return {"scan": found, **result}

	return _handheld("Pick", location, warehouse, run, ("WMS Pick Wave", wave), source)


@frappe.whitelist()
def pick_short(wave: str, line: str, found_qty: float, reason: str, source: str | None = None) -> dict:
	warehouse = frappe.db.get_value("WMS Pick Wave", wave, "warehouse")
	require_warehouse_access(warehouse)
	require_task("pick")
	location = frappe.db.get_value("WMS Pick Line", line, "location")

	def run():
		return picking.confirm_pick(wave, line, flt(found_qty), short_reason=reason or "Not Enough")

	return _handheld("Pick", location, warehouse, run, ("WMS Pick Wave", wave), source)


# ---------------------------------------------------------------- handheld: moves
@frappe.whitelist()
def move_queue(warehouse: str) -> list:
	require_warehouse_access(warehouse)
	return frappe.get_all(
		"WMS Move Task",
		filters={"warehouse": warehouse, "status": ("in", ("Open", "In Progress"))},
		fields=[
			"name",
			"task_type",
			"item_code",
			"item_name",
			"batch_no",
			"qty",
			"from_location",
			"to_location",
			"priority",
			"reason",
		],
		order_by="creation asc",
		limit=100,
	)


@frappe.whitelist()
def move_confirm(task: str, location: str, qty: float | None = None, source: str | None = None) -> dict:
	warehouse = frappe.db.get_value("WMS Move Task", task, "warehouse")
	require_warehouse_access(warehouse)
	require_task("move")

	def run():
		found = _location_scan(location, warehouse)
		target = frappe.db.get_value("WMS Move Task", task, "to_location")
		if found["value"] != target:
			frappe.throw(_("Take it to {0}.").format(target), title=_("Wrong Location"))
		replenishment.complete_move(task, flt(qty) or None)
		return {"scan": found}

	return _handheld("Move", location, warehouse, run, ("WMS Move Task", task), source)


@frappe.whitelist()
def move_stock(
	warehouse: str,
	from_location: str,
	to_location: str,
	item: str,
	qty: float,
	reason: str | None = None,
	source: str | None = None,
) -> dict:
	require_warehouse_access(warehouse)
	require_task("move")

	def run():
		src = _location_scan(from_location, warehouse)
		dst = _location_scan(to_location, warehouse)
		scanned = _item_scan(item)
		amount = flt(qty)
		batch_no = scanned.get("batch_no")
		if not batch_no:
			batches = [
				r.batch_no
				for r in ledger.stock_rows(warehouse, scanned["item_code"])
				if r.location == src["value"]
			]
			if len(set(batches)) > 1:
				frappe.throw(
					_("{0} holds several batches of {1}: scan the batch.").format(
						src["value"], scanned["item_code"]
					)
				)
			batch_no = batches[0] if batches else None
		name = replenishment.move_now(
			warehouse, src["value"], dst["value"], scanned["item_code"], amount, batch_no, reason
		)
		return {"scan": dst, "task": name}

	return _handheld("Move", to_location, warehouse, run, None, source)


@frappe.whitelist()
def complete_move(task: str, qty: float | None = None) -> str:
	doc = frappe.get_doc("WMS Move Task", task)
	doc.check_permission("write")
	return replenishment.complete_move(task, flt(qty) or None)


# ---------------------------------------------------------------- handheld: counting
@frappe.whitelist()
def count_queue(warehouse: str) -> list:
	require_warehouse_access(warehouse)
	counts = frappe.get_all(
		"WMS Cycle Count",
		filters={"warehouse": warehouse, "status": ("in", ("In Progress", "Recount"))},
		fields=["name", "status", "count_type", "scheduled_date", "blind_count", "assigned_to"],
		order_by="scheduled_date asc",
	)
	for c in counts:
		c["locations"] = frappe.db.sql_list(
			"""select distinct location from `tabWMS Count Line` where parent = %s and status in ('Pending', 'Recount')
			order by location""",
			c.name,
		)
	return [c for c in counts if c["locations"]]


@frappe.whitelist()
def count_location(cycle_count: str, location: str) -> dict:
	doc = frappe.get_doc("WMS Cycle Count", cycle_count)
	require_warehouse_access(doc.warehouse)
	blind = cint(doc.blind_count)
	lines = [
		{
			"item_code": line.item_code,
			"item_name": line.item_name,
			"batch_no": line.batch_no,
			"status": line.status,
			"system_qty": None if blind else line.system_qty,
			"barcodes": scanning.item_barcodes(line.item_code),
		}
		for line in doc.lines
		if line.location == location
		and line.item_code
		and (doc.status != "Recount" or line.status == "Recount")
	]
	return {"status": doc.status, "blind": blind, "lines": lines}


@frappe.whitelist()
def count_submit(cycle_count: str, location: str, rows, source: str | None = None) -> dict:
	warehouse = frappe.db.get_value("WMS Cycle Count", cycle_count, "warehouse")
	require_warehouse_access(warehouse)
	require_task("count")

	def run():
		counted = []
		for r in _rows(rows):
			scanned = scanning.resolve(r.get("item")) if r.get("item") else {}
			code = r.get("item_code") or scanned.get("item_code")
			if code:
				counted.append(
					{
						"item_code": code,
						"batch_no": r.get("batch_no") or scanned.get("batch_no"),
						"qty": flt(r.get("qty")),
					}
				)
		result = counting.record(cycle_count, location, counted)
		if not result["pending"]:
			result["status"] = counting.complete(cycle_count)
		return {"scan": {"kind": "Location", "value": location}, **result}

	return _handheld("Count", location, warehouse, run, ("WMS Cycle Count", cycle_count), source)


# ---------------------------------------------------------------- handheld: problems
@frappe.whitelist()
def report_issue(
	warehouse: str,
	exception_type: str,
	location: str | None = None,
	item: str | None = None,
	qty: float | None = None,
	description: str | None = None,
	quarantine: int = 0,
	count: int = 0,
) -> dict:
	require_warehouse_access(warehouse)
	scanned = scanning.resolve(item) if item else {}
	name = raise_issue(
		exception_type,
		warehouse,
		location=location or None,
		item_code=scanned.get("item_code"),
		batch_no=scanned.get("batch_no"),
		qty=flt(qty) or None,
		description=description,
		quarantine=bool(cint(quarantine)),
		count=bool(cint(count)),
	)
	return {"ok": True, "name": name}


@frappe.whitelist()
def resolve_exception(name: str, resolution: str, notes: str | None = None) -> None:
	resolve_issue(name, resolution, notes)


@frappe.whitelist()
def exception_action(name: str, action: str, qty: float | None = None) -> str:
	"""The follow-up buttons of an exception: count its location, or move the goods to quarantine."""
	doc = frappe.get_doc("WMS Exception", name)
	doc.check_permission("write")
	require_role(SUPERVISOR, CONTROLLER)
	if action == "count":
		return doc.start_count()
	if action == "quarantine":
		return doc.quarantine(flt(qty) or None)
	frappe.throw(_("Unknown action {0}.").format(action))


# ---------------------------------------------------------------- pack station
@frappe.whitelist()
def pack_queue(station: str) -> dict:
	warehouse = frappe.db.get_value("WMS Pack Station", station, "warehouse")
	require_warehouse_access(warehouse)
	waiting = frappe.db.sql(
		"""select o.sales_order, o.customer_name, o.status, o.tote, w.name as wave, w.priority
		from `tabWMS Wave Order` o join `tabWMS Pick Wave` w on w.name = o.parent
		where w.warehouse = %s and w.status in ('Picking', 'Picked', 'Packing') and o.status in ('Picked', 'Short')
			and (ifnull(w.pack_station, '') in ('', %s))
		order by field(w.priority, 'Urgent', 'High', 'Normal', 'Low'), w.released_on""",
		(warehouse, station),
		as_dict=True,
	)
	busy = frappe.get_all(
		"WMS Packing",
		filters={"pack_station": station, "status": "Packing"},
		fields=["name", "sales_order", "customer_name", "packed_qty", "total_qty"],
	)
	return {"waiting": waiting, "packing": busy}


@frappe.whitelist()
def pack_open(station: str, ref: str) -> dict:
	"""Start packing from a scan: a tote, a Sales Order or a packing."""
	warehouse = frappe.db.get_value("WMS Pack Station", station, "warehouse")
	require_warehouse_access(warehouse)
	require_task("pack")

	def run():
		found = scanning.resolve(ref, warehouse)
		if found["kind"] == "Handling Unit":
			orders = frappe.get_all(
				"WMS Handling Unit Item",
				filters={"parent": found["value"], "parenttype": "WMS Handling Unit"},
				pluck="sales_order",
				distinct=True,
			)
			orders = [o for o in orders if o]
			if not orders:
				frappe.throw(_("Tote {0} is empty.").format(found["value"]))
			sales_order = orders[0]
		elif found["kind"] == "Order" and found.get("doctype") == "WMS Packing":
			return {"scan": found, "packing": found["value"]}
		elif found["kind"] == "Order":
			sales_order = found["value"]
		else:
			frappe.throw(_("Scan a tote or a Sales Order."))
		return {"scan": found, "packing": packing.open_packing(sales_order, station=station)}

	return _handheld("Pack", ref, warehouse, run, None, None)


@frappe.whitelist()
def pack_state(packing_name: str) -> dict:
	doc = frappe.get_doc("WMS Packing", packing_name)
	require_warehouse_access(doc.warehouse)
	return {
		"doc": doc.as_dict(),
		"carton": packing.current_carton(doc) if doc.status == "Packing" else None,
		"suggestion": packing.suggestion(packing_name) if doc.status == "Packing" else [],
		"cartons": frappe.get_all(
			"WMS Carton Type", filters={"is_active": 1}, pluck="name", order_by="sort_order asc"
		),
		"weigh": setting_int("weigh_cartons", 1),
	}


@frappe.whitelist()
def pack_scan(
	packing_name: str,
	raw: str,
	carton_no: int | None = None,
	qty: float | None = None,
	source: str | None = None,
) -> dict:
	warehouse = frappe.db.get_value("WMS Packing", packing_name, "warehouse")
	require_warehouse_access(warehouse)

	def run():
		scanned = _item_scan(raw)
		amount = (flt(qty) or flt(scanned.get("qty")) or 1) * (flt(scanned.get("factor")) or 1)
		result = packing.pack_item(
			packing_name, scanned["item_code"], amount, scanned.get("batch_no"), cint(carton_no) or None
		)
		return {"scan": scanned, **result}

	return _handheld("Pack", raw, warehouse, run, ("WMS Packing", packing_name), source)


@frappe.whitelist()
def pack_close_carton(
	packing_name: str,
	carton_no: int | None = None,
	carton_type: str | None = None,
	weight: float | None = None,
	tracking_no: str | None = None,
) -> dict:
	warehouse = frappe.db.get_value("WMS Packing", packing_name, "warehouse")
	require_warehouse_access(warehouse)
	return packing.close_carton(
		packing_name,
		cint(carton_no) or None,
		carton_type,
		None if weight in (None, "") else flt(weight),
		tracking_no,
	)


@frappe.whitelist()
def pack_complete(packing_name: str) -> dict:
	warehouse = frappe.db.get_value("WMS Packing", packing_name, "warehouse")
	require_warehouse_access(warehouse)
	require_task("pack")
	return {"delivery_note": packing.complete(packing_name)}


# ---------------------------------------------------------------- wave planner
@frappe.whitelist()
def wave_candidates(warehouse: str, up_to: str | None = None, customer: str | None = None) -> list:
	require_warehouse_access(warehouse)
	require_role(SUPERVISOR)
	return picking.candidates(warehouse, up_to or add_days(nowdate(), 7), customer)


@frappe.whitelist()
def create_wave(
	warehouse: str,
	orders,
	planned_date: str | None = None,
	pack_station: str | None = None,
	carrier: str | None = None,
	wave_type: str = "Batch",
	priority: str = "Normal",
	assigned_to: str | None = None,
	release: int = 0,
) -> dict:
	require_warehouse_access(warehouse)
	require_role(SUPERVISOR)
	name = picking.create_wave(
		warehouse, _rows(orders), planned_date, pack_station, carrier, wave_type, priority, assigned_to
	)
	result = picking.release(name) if cint(release) else {}
	return {"wave": name, **result}


@frappe.whitelist()
def release_wave(wave: str) -> dict:
	require_warehouse_access(frappe.db.get_value("WMS Pick Wave", wave, "warehouse"))
	require_role(SUPERVISOR)
	return picking.release(wave)


@frappe.whitelist()
def cancel_wave(wave: str) -> None:
	require_warehouse_access(frappe.db.get_value("WMS Pick Wave", wave, "warehouse"))
	require_role(SUPERVISOR)
	picking.cancel(wave)


@frappe.whitelist()
def active_waves(warehouse: str) -> list:
	require_warehouse_access(warehouse)
	return frappe.get_all(
		"WMS Pick Wave",
		filters={
			"warehouse": warehouse,
			"status": ("in", ("Draft", "Released", "Picking", "Picked", "Packing")),
		},
		fields=[
			"name",
			"status",
			"priority",
			"planned_date",
			"progress",
			"total_lines",
			"picked_lines",
			"short_lines",
			"route_distance",
			"distance_saved",
			"estimated_minutes",
			"assigned_to",
			"pack_station",
		],
		order_by="creation desc",
	)


# ---------------------------------------------------------------- warehouse map
@frappe.whitelist()
def warehouse_map(warehouse: str) -> dict:
	require_warehouse_access(warehouse)
	wh = wms_warehouse(warehouse, active_only=False)
	locations = frappe.db.sql(
		"""select l.name, l.aisle, l.bay, l.level, l.location_type, l.zone, l.status, l.x, l.y, l.fill_percent,
			l.occupancy, l.qty_on_hand, l.item_count, l.velocity_class, z.color as zone_color,
			(select min(s.expiry_date) from `tabWMS Location Stock` s where s.location = l.name and s.qty > 0) as soonest_expiry
		from `tabWMS Location` l left join `tabWMS Zone` z on z.name = l.zone
		where l.warehouse = %s order by l.x, l.y, l.level""",
		warehouse,
		as_dict=True,
	)
	zones = frappe.get_all(
		"WMS Zone", filters={"warehouse": warehouse}, fields=["name", "zone_name", "color", "zone_type"]
	)
	return {
		"locations": locations,
		"zones": zones,
		"dock": [flt(wh.dock_x), flt(wh.dock_y)] if wh else [0, 0],
		"aisle_length": flt(wh.aisle_length) if wh else 30,
		"today": nowdate(),
	}


@frappe.whitelist()
def location_detail(location: str) -> dict:
	loc = frappe.get_doc("WMS Location", location)
	require_warehouse_access(loc.warehouse)
	return {
		"location": loc.as_dict(),
		"contents": frappe.get_all(
			"WMS Location Stock",
			filters={"location": location},
			fields=[
				"item_code",
				"item_name",
				"batch_no",
				"expiry_date",
				"qty",
				"reserved_qty",
				"first_in_on",
			],
		),
		"movements": frappe.get_all(
			"WMS Stock Ledger",
			filters={"location": location},
			fields=[
				"posting_datetime",
				"movement",
				"item_code",
				"qty_change",
				"qty_after",
				"reference_type",
				"reference_name",
				"voucher_type",
				"voucher_no",
				"user",
			],
			order_by="creation desc",
			limit=15,
		),
	}


@frappe.whitelist()
def wave_route(wave: str) -> dict:
	doc = frappe.get_doc("WMS Pick Wave", wave)
	require_warehouse_access(doc.warehouse)
	return {
		"route": json.loads(doc.route_json) if doc.route_json else None,
		"distance": doc.route_distance,
		"saved": doc.distance_saved,
		"method": doc.route_method,
	}


# ---------------------------------------------------------------- control tower
@frappe.whitelist()
def control_tower(warehouse: str) -> dict:
	require_warehouse_access(warehouse)
	today = nowdate()
	open_ = ("Open", "In Progress")

	def count(doctype, **filters):
		return frappe.db.count(doctype, {"warehouse": warehouse, **filters})

	kpis = {
		"putaways": count("WMS Putaway Task", status=("in", open_)),
		"moves": count("WMS Move Task", status=("in", open_)),
		"waves": count("WMS Pick Wave", status=("in", ("Released", "Picking"))),
		"to_pack": frappe.db.sql(
			"""select count(*) from `tabWMS Wave Order` o join `tabWMS Pick Wave` w on w.name = o.parent
			where w.warehouse = %s and o.status in ('Picked', 'Short')""",
			warehouse,
		)[0][0],
		"counts": count("WMS Cycle Count", status=("in", ("In Progress", "Recount", "Pending Approval"))),
		"exceptions": count("WMS Exception", status=("in", ("Open", "In Progress"))),
		"shipped_today": frappe.db.sql(
			"""select count(*) from `tabWMS Packing` where warehouse = %s and date(completed_on) = %s and status in ('Packed', 'Shipped')""",
			(warehouse, today),
		)[0][0],
	}
	oldest = frappe.db.sql(
		"""select name, item_code, qty, from_location, suggested_location, creation, priority
		from `tabWMS Putaway Task` where warehouse = %s and status in ('Open', 'In Progress') order by creation asc limit 8""",
		warehouse,
		as_dict=True,
	)
	operators = frappe.db.sql(
		"""select picked_by as user, count(*) as lines, sum(picked_qty) as units,
			timestampdiff(minute, min(picked_at), max(picked_at)) as minutes
		from `tabWMS Pick Line` l join `tabWMS Pick Wave` w on w.name = l.parent
		where w.warehouse = %s and date(l.picked_at) = %s and ifnull(l.picked_by, '') != ''
		group by picked_by order by lines desc""",
		(warehouse, today),
		as_dict=True,
	)
	for o in operators:
		o["full_name"] = frappe.utils.get_fullname(o.user)
		o["per_hour"] = round(o.lines / (o.minutes / 60.0), 1) if o.minutes and o.minutes >= 5 else None
	dock = frappe.get_all(
		"WMS Dock Appointment",
		filters={
			"warehouse": warehouse,
			"scheduled_start": ("between", [f"{today} 00:00:00", f"{today} 23:59:59"]),
		},
		fields=[
			"name",
			"direction",
			"status",
			"scheduled_start",
			"scheduled_end",
			"party_name",
			"carrier",
			"dock_door",
			"vehicle_no",
		],
		order_by="scheduled_start asc",
	)
	exceptions = frappe.get_all(
		"WMS Exception",
		filters={"warehouse": warehouse, "status": ("in", ("Open", "In Progress"))},
		fields=["name", "exception_type", "location", "item_code", "qty", "reported_on"],
		order_by="creation desc",
		limit=8,
	)
	waves = active_waves(warehouse)
	return {
		"kpis": kpis,
		"oldest_putaways": oldest,
		"operators": operators,
		"dock": dock,
		"exceptions": exceptions,
		"waves": waves,
		"now": now_datetime(),
	}


# ---------------------------------------------------------------- warehouse set-up
@frappe.whitelist()
def activate_warehouse(warehouse: str, create_putaway: int = 0) -> dict:
	require_role()
	return ledger.activate(warehouse, bool(cint(create_putaway)))


@frappe.whitelist()
def generate_locations(
	warehouse: str,
	aisles: str,
	bay_from: int = 1,
	bay_to: int = 10,
	level_from: int = 1,
	level_to: int = 1,
	zone: str | None = None,
	location_type: str = "Storage",
	pick_face_levels: str = "",
	max_volume: float = 0,
	max_weight: float = 0,
	max_items: int = 0,
) -> dict:
	require_role(SUPERVISOR)
	return layout.generate(
		warehouse,
		aisles,
		cint(bay_from),
		cint(bay_to),
		cint(level_from),
		cint(level_to),
		zone,
		location_type,
		pick_face_levels,
		flt(max_volume),
		flt(max_weight),
		cint(max_items),
	)


@frappe.whitelist()
def sync_warehouse(warehouse: str) -> dict:
	"""Repair: bring every location total of a warehouse in line with ERPNext (differences go to unlocated stock)."""
	require_role(CONTROLLER)
	return ledger.sync_warehouse(warehouse)


# ---------------------------------------------------------------- cycle counts (desk)
@frappe.whitelist()
def plan_count(
	warehouse: str,
	count_type: str = "Locations",
	locations=None,
	zone: str | None = None,
	item_code: str | None = None,
	velocity_class: str | None = None,
	blind: int | None = None,
) -> str:
	require_warehouse_access(warehouse)
	require_role(SUPERVISOR, CONTROLLER)
	return counting.create(
		warehouse,
		count_type,
		locations=_rows(locations),
		zone=zone,
		item_code=item_code,
		velocity_class=velocity_class,
		blind=None if blind is None else cint(blind),
	)


@frappe.whitelist()
def count_action(cycle_count: str, action: str):
	"""Start, Complete, Approve (post) or Cancel a cycle count."""
	doc = frappe.get_doc("WMS Cycle Count", cycle_count)
	require_warehouse_access(doc.warehouse)
	if action == "start":
		require_role(SUPERVISOR, CONTROLLER)
		return counting.start(cycle_count)
	if action == "complete":
		require_role(SUPERVISOR, CONTROLLER)
		return counting.complete(cycle_count)
	if action == "approve":
		require_role(CONTROLLER)
		return counting.post(cycle_count)
	if action == "cancel":
		require_role(SUPERVISOR, CONTROLLER)
		return counting.cancel(cycle_count)
	frappe.throw(_("Unknown action {0}.").format(action))


# ---------------------------------------------------------------- tasks, dock, demo
@frappe.whitelist()
def cancel_task(doctype: str, name: str) -> None:
	if doctype not in ("WMS Putaway Task", "WMS Move Task"):
		frappe.throw(_("Not a WareFlow task."))
	frappe.get_doc(doctype, name).check_permission("write")
	require_role(SUPERVISOR)
	if doctype == "WMS Putaway Task":
		putaway.cancel(name)
	else:
		replenishment.cancel_move(name)


@frappe.whitelist()
def dock_status(appointment: str, status: str) -> dict:
	doc = frappe.get_doc("WMS Dock Appointment", appointment)
	doc.check_permission("write")
	return doc.update_status(status)


@frappe.whitelist()
def replenish_now(warehouse: str) -> int:
	require_warehouse_access(warehouse)
	require_role(SUPERVISOR)
	return replenishment.check_warehouse(warehouse)


@frappe.whitelist()
def refresh_velocity() -> dict:
	"""Recalculate the ABC classes now (normally done every night)."""
	require_role(SUPERVISOR, CONTROLLER)
	from ware_flow.utils import velocity

	classes = velocity.refresh_velocity()
	return {c: sum(1 for v in classes.values() if v == c) for c in ("A", "B", "C")}


@frappe.whitelist()
def load_sample_data() -> dict:
	require_role()
	from ware_flow.utils import demo

	return demo.load()
