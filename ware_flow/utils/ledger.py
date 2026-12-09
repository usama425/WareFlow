"""WareFlow's location sub-ledger.

ERPNext keeps stock per warehouse. WareFlow keeps the same stock per location inside each WMS warehouse:

- every ERPNext stock ledger entry in a WMS warehouse is mirrored here. Receipts go to the location written on
  the voucher row, else to the receiving dock (with a putaway task); issues come from the row's location, else
  from wherever the stock is (picked goods first, FEFO);
- cancellations reverse exactly what was mirrored, from wherever that stock has moved to since;
- a Stock Reconciliation made in ERPNext is followed by bringing the warehouse's location totals in line with
  ERPNext (WareFlow's own cycle counts post location by location instead);
- WareFlow's own moves (putaway, picks, replenishment) move stock between locations without touching ERPNext.

Balances live in WMS Location Stock (one row per location, item and batch, locked while it changes) and every
change is written to WMS Stock Ledger.
"""

import contextlib
import hashlib

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from ware_flow.utils import erpnext as erp
from ware_flow.utils.calculations import EPS, location_xy, occupancy
from ware_flow.utils.settings import request_cache, setting_int, wms_warehouse

# where stock is taken from when nothing says otherwise: goods picked and waiting to ship first, the dock last
OUT_ORDER = {
	"Packing": 0,
	"Staging": 1,
	"Pick Face": 2,
	"Storage": 3,
	"Bulk": 4,
	"Returns": 5,
	"Receiving": 6,
	"Dock Door": 7,
	"Quarantine": 8,
}
STANDARD = {
	# field on WMS Warehouse: (code suffix, location type, name)
	"receiving_location": ("RECV", "Receiving", "Receiving dock"),
	"packing_location": ("PACK", "Packing", "Packing area"),
	"default_location": ("BULK", "Bulk", "Unlocated stock"),
	"quarantine_location": ("QA", "Quarantine", "Quarantine"),
}


def stock_key(location: str, item_code: str, batch_no: str | None = None) -> str:
	return hashlib.sha1(f"{location}\x1f{item_code}\x1f{batch_no or ''}".encode()).hexdigest()[:20]


def location_row(location: str):
	cache = request_cache("location")
	if location not in cache:
		cache[location] = frappe.db.get_value(
			"WMS Location",
			location,
			["name", "warehouse", "zone", "location_type", "status", "x", "y"],
			as_dict=True,
		)
	return cache[location]


def valid_location(location: str | None, warehouse: str) -> str | None:
	row = location_row(location) if location else None
	return location if row and row.warehouse == warehouse else None


# ---------------------------------------------------------------- posting
def post(
	location: str,
	item_code: str,
	qty: float,
	batch_no: str | None = None,
	*,
	movement: str,
	reference: tuple | None = None,
	voucher: dict | None = None,
	posting=None,
	remarks: str | None = None,
	reversal_of: str | None = None,
	allow_negative: bool = False,
) -> str | None:
	"""Add (qty > 0) or take (qty < 0) stock at a location and write the ledger row."""
	qty = flt(qty, 6)
	if abs(qty) <= EPS:
		return None
	loc = location_row(location)
	if not loc:
		frappe.throw(_("Location {0} does not exist.").format(location))
	batch_no = batch_no or None
	key = stock_key(location, item_code, batch_no)
	now = get_datetime(posting) if posting else now_datetime()
	row = _lock_row(key)
	if not row:
		if qty < -EPS and not allow_negative:
			frappe.throw(
				_("There is no {0} in location {1}.").format(item_code, location), title=_("Not Here")
			)
		# someone else may have created it a moment ago
		with contextlib.suppress(frappe.DuplicateEntryError):
			frappe.get_doc(
				{
					"doctype": "WMS Location Stock",
					"location": location,
					"warehouse": loc.warehouse,
					"zone": loc.zone,
					"item_code": item_code,
					"item_name": frappe.get_cached_value("Item", item_code, "item_name"),
					"batch_no": batch_no,
					"expiry_date": erp.batch_expiry(batch_no),
					"qty": 0,
					"reserved_qty": 0,
					"available_qty": 0,
					"first_in_on": now,
				}
			).insert(ignore_permissions=True, ignore_links=True, set_name=key)
		row = _lock_row(key)
	new_qty = flt(row.qty) + qty
	if new_qty < -EPS and not allow_negative:
		frappe.throw(
			_("Only {0} of {1} are in location {2}.").format(flt(row.qty), item_code, location),
			title=_("Not Enough Here"),
		)
	if abs(new_qty) <= EPS and flt(row.reserved_qty) <= EPS:
		frappe.db.delete("WMS Location Stock", key)
	else:
		values = {"qty": new_qty, "available_qty": new_qty - flt(row.reserved_qty), "last_movement_on": now}
		if flt(row.qty) <= EPS and qty > 0:
			values["first_in_on"] = now
		frappe.db.set_value("WMS Location Stock", key, values, update_modified=False)
	voucher = voucher or {}
	ledger = frappe.get_doc(
		{
			"doctype": "WMS Stock Ledger",
			"posting_datetime": now,
			"warehouse": loc.warehouse,
			"location": location,
			"item_code": item_code,
			"batch_no": batch_no,
			"movement": movement,
			"qty_change": qty,
			"qty_after": new_qty,
			"reference_type": reference[0] if reference else None,
			"reference_name": reference[1] if reference else None,
			"voucher_type": voucher.get("voucher_type"),
			"voucher_no": voucher.get("voucher_no"),
			"voucher_detail_no": voucher.get("voucher_detail_no"),
			"reversal_of": reversal_of,
			"user": frappe.session.user,
			"remarks": remarks,
		}
	)
	ledger.flags.ignore_permissions = True
	ledger.flags.ignore_links = True
	ledger.insert()
	refresh_location(location)
	return ledger.name


def _lock_row(key: str):
	rows = frappe.db.sql(
		"select qty, reserved_qty from `tabWMS Location Stock` where name = %s for update", key, as_dict=True
	)
	return rows[0] if rows else None


def move(
	from_location: str,
	to_location: str,
	item_code: str,
	qty: float,
	batch_no: str | None = None,
	*,
	movement: str,
	reference: tuple | None = None,
	remarks: str | None = None,
) -> None:
	"""Move stock between two locations of one warehouse. ERPNext doesn't see it: the warehouse total is the
	same."""
	if from_location == to_location:
		frappe.throw(_("The goods are already in {0}.").format(to_location))
	src, dst = location_row(from_location), location_row(to_location)
	if not src or not dst:
		frappe.throw(_("Unknown location."))
	if src.warehouse != dst.warehouse:
		frappe.throw(
			_("{0} and {1} are in different warehouses: use an ERPNext Stock Entry.").format(
				from_location, to_location
			)
		)
	post(
		from_location, item_code, -flt(qty), batch_no, movement=movement, reference=reference, remarks=remarks
	)
	post(to_location, item_code, flt(qty), batch_no, movement=movement, reference=reference, remarks=remarks)


def reserve(location: str, item_code: str, batch_no: str | None, qty: float) -> None:
	"""Reserve (qty > 0) or release (qty < 0) stock for picks."""
	key = stock_key(location, item_code, batch_no)
	row = _lock_row(key)
	if not row:
		return
	reserved = max(flt(row.reserved_qty) + flt(qty), 0)
	if abs(flt(row.qty)) <= EPS and reserved <= EPS:
		frappe.db.delete("WMS Location Stock", key)
		return
	frappe.db.set_value(
		"WMS Location Stock",
		key,
		{"reserved_qty": reserved, "available_qty": flt(row.qty) - reserved},
		update_modified=False,
	)


def refresh_location(location: str) -> None:
	"""Recompute what a location holds, how full it is, and its occupancy."""
	agg = frappe.db.sql(
		"""select coalesce(sum(s.qty), 0) as qty, count(distinct s.item_code) as items,
			coalesce(sum(s.qty * coalesce(p.unit_volume, 0)), 0) as volume,
			coalesce(sum(s.qty * coalesce(p.unit_weight, 0)), 0) as weight
		from `tabWMS Location Stock` s left join `tabWMS Item Profile` p on p.name = s.item_code
		where s.location = %s and s.qty > 0""",
		location,
		as_dict=True,
	)[0]
	limits = frappe.db.get_value("WMS Location", location, ["max_volume", "max_weight"], as_dict=True) or {}
	shares = []
	if flt(limits.get("max_volume")):
		shares.append(flt(agg.volume) / flt(limits["max_volume"]) * 100)
	if flt(limits.get("max_weight")):
		shares.append(flt(agg.weight) / flt(limits["max_weight"]) * 100)
	fill = round(max(shares), 1) if shares else (0.0 if flt(agg.qty) <= EPS else 50.0)
	frappe.db.set_value(
		"WMS Location",
		location,
		{
			"qty_on_hand": flt(agg.qty),
			"item_count": cint(agg.items),
			"used_volume": flt(agg.volume),
			"used_weight": flt(agg.weight),
			"fill_percent": min(fill, 999),
			"occupancy": occupancy(fill, flt(agg.qty)),
			"last_movement_on": now_datetime(),
		},
		update_modified=False,
	)


# ---------------------------------------------------------------- reading stock
def stock_rows(warehouse: str, item_code: str, batch_no=None, any_batch: bool = True) -> list:
	"""Every location holding an item in a warehouse, with what makes it a good place to take from."""
	conditions, args = "", {"wh": warehouse, "item": item_code}
	if batch_no or not any_batch:
		conditions = " and ifnull(s.batch_no, '') = %(batch)s"
		args["batch"] = batch_no or ""
	return frappe.db.sql(
		f"""select s.name, s.location, s.batch_no, s.qty, s.reserved_qty, s.expiry_date, s.first_in_on,
			l.location_type, l.pick_sequence, l.status
		from `tabWMS Location Stock` s join `tabWMS Location` l on l.name = s.location
		where s.warehouse = %(wh)s and s.item_code = %(item)s and s.qty > 0{conditions}""",
		args,
		as_dict=True,
	)


def allocate_out(
	warehouse: str, item_code: str, qty: float, batch_no=None, prefer=(), respect_reserved=False
):
	"""Where to take `qty` from when ERPNext ships or issues stock: the preferred locations first, then picked
	goods waiting to ship, pick faces, storage, bulk, and the dock last; earliest expiry first within each.
	Returns ([(location, batch_no, qty)], short)."""
	rows = stock_rows(
		warehouse, item_code, batch_no, any_batch=batch_no is None and erp.is_batch_item(item_code)
	)
	prefer = [p for p in prefer if p]

	def rank(r):
		pos = prefer.index(r.location) if r.location in prefer else len(prefer)
		return (
			pos,
			OUT_ORDER.get(r.location_type, 9),
			str(r.expiry_date or "9999"),
			str(r.first_in_on or "9999"),
			r.location,
		)

	out, left = [], flt(qty)
	for r in sorted(rows, key=rank):
		if left <= EPS:
			break
		have = flt(r.qty) - (flt(r.reserved_qty) if respect_reserved else 0)
		if have <= EPS:
			continue
		take = min(have, left)
		out.append((r.location, r.batch_no, take))
		left -= take
	return out, max(round(left, 6), 0.0)


def take(
	warehouse_row,
	item_code: str,
	qty: float,
	batch_no=None,
	*,
	prefer=(),
	movement: str,
	voucher=None,
	reference=None,
	posting=None,
	remarks=None,
) -> float:
	"""Take stock out of a warehouse for an ERPNext transaction, from the best locations. If WareFlow has less
	than ERPNext shipped (it shouldn't), the rest is booked negative on the unlocated-stock location and
	reported as an exception. Returns the quantity that could not be found."""
	picks, short = allocate_out(warehouse_row.name, item_code, qty, batch_no, prefer)
	for location, batch, q in picks:
		post(
			location,
			item_code,
			-q,
			batch,
			movement=movement,
			voucher=voucher,
			reference=reference,
			posting=posting,
			remarks=remarks,
		)
	if short > EPS:
		fallback = warehouse_row.default_location or warehouse_row.receiving_location
		post(
			fallback,
			item_code,
			-short,
			batch_no,
			movement=movement,
			voucher=voucher,
			reference=reference,
			posting=posting,
			remarks=_("Not found in any location"),
			allow_negative=True,
		)
		_later_issue(
			"Ledger Difference",
			warehouse_row.name,
			fallback,
			item_code,
			batch_no,
			short,
			_("ERPNext issued {0} more than WareFlow had in its locations.").format(short),
			voucher,
		)
	return short


def _later_issue(kind, warehouse, location, item_code, batch_no, qty, description, voucher=None):
	"""Exceptions found while ERPNext posts stock are raised once the posting is done, so a problem in WareFlow
	can never stop an ERPNext transaction."""
	try:
		from ware_flow.utils.issues import raise_issue

		reference = (voucher.get("voucher_type"), voucher.get("voucher_no")) if voucher else None
		raise_issue(
			kind,
			warehouse,
			location=location,
			item_code=item_code,
			batch_no=batch_no,
			qty=qty,
			description=description,
			reference=reference,
		)
	except Exception:
		frappe.log_error(title="WareFlow: could not record an exception")


# ---------------------------------------------------------------- ERPNext hooks
def movement_for(sle, qty: float) -> str:
	incoming = qty > 0
	if sle.voucher_type in ("Purchase Receipt", "Purchase Invoice"):
		return "Receipt" if incoming else "Issue"
	if sle.voucher_type in ("Delivery Note", "Sales Invoice"):
		return "Receipt" if incoming else "Shipment"
	if sle.voucher_type == "Stock Entry":
		purpose = erp.stock_entry_purpose(sle.voucher_no)
		if purpose == "Material Receipt":
			return "Receipt"
		if purpose == "Material Issue":
			return "Issue"
		return "Transfer"
	return "Receipt" if incoming else "Issue"


def on_sle_submit(doc, method=None):
	"""Mirror an ERPNext stock ledger entry of a WMS warehouse into the locations."""
	if getattr(doc, "via_landed_cost_voucher", False) or doc.voucher_type == "Stock Reconciliation":
		return
	wh = wms_warehouse(doc.warehouse)
	if not wh:
		return
	if cint(doc.is_cancelled):
		reverse_voucher_row(doc, wh)
		return
	if abs(flt(doc.actual_qty)) <= EPS:
		return
	wh = ensure_standard_locations(wh)
	voucher = {
		"voucher_type": doc.voucher_type,
		"voucher_no": doc.voucher_no,
		"voucher_detail_no": doc.voucher_detail_no,
	}
	chosen = valid_location(erp.row_location(doc), doc.warehouse)
	posting = doc.get("posting_datetime") or None
	for batch_no, qty in erp.sle_batches(doc):
		movement = movement_for(doc, qty)
		if qty > 0:
			target = chosen or wh.receiving_location
			post(target, doc.item_code, qty, batch_no, movement=movement, voucher=voucher, posting=posting)
			if not chosen and setting_int("auto_putaway", 1):
				_putaway_later(wh.name, doc.item_code, qty, batch_no, target, voucher, posting)
		else:
			take(
				wh,
				doc.item_code,
				-qty,
				batch_no,
				prefer=[chosen],
				movement=movement,
				voucher=voucher,
				posting=posting,
			)


def _putaway_later(warehouse, item_code, qty, batch_no, from_location, voucher, posting):
	try:
		from ware_flow.utils import putaway

		putaway.create_tasks(
			warehouse, item_code, qty, batch_no, from_location, voucher=voucher, received_on=posting
		)
	except Exception:
		frappe.log_error(title="WareFlow: could not create a putaway task")


def reverse_voucher_row(sle, wh) -> None:
	"""ERPNext cancelled a voucher: undo what WareFlow mirrored for this row, from wherever that stock is now."""
	filters = {
		"voucher_type": sle.voucher_type,
		"voucher_no": sle.voucher_no,
		"item_code": sle.item_code,
		"warehouse": sle.warehouse,
		"is_reversed": 0,
		"reversal_of": ("is", "not set"),
	}
	if sle.voucher_detail_no:
		filters["voucher_detail_no"] = sle.voucher_detail_no
	entries = frappe.get_all(
		"WMS Stock Ledger",
		filters=filters,
		fields=["name", "location", "batch_no", "qty_change"],
		order_by="creation asc",
	)
	if not entries:
		return
	voucher = {
		"voucher_type": sle.voucher_type,
		"voucher_no": sle.voucher_no,
		"voucher_detail_no": sle.voucher_detail_no,
	}
	moved_to = _cancel_putaways(sle)
	for e in entries:
		if flt(e.qty_change) > 0:
			take(
				wh,
				sle.item_code,
				flt(e.qty_change),
				e.batch_no,
				prefer=[e.location, *moved_to],
				movement="Reversal",
				voucher=voucher,
				remarks=_("Cancelled {0} {1}").format(sle.voucher_type, sle.voucher_no),
			)
		else:
			post(
				e.location,
				sle.item_code,
				-flt(e.qty_change),
				e.batch_no,
				movement="Reversal",
				voucher=voucher,
				reversal_of=e.name,
				remarks=_("Cancelled {0} {1}").format(sle.voucher_type, sle.voucher_no),
			)
		frappe.db.set_value("WMS Stock Ledger", e.name, "is_reversed", 1, update_modified=False)


def _cancel_putaways(sle) -> list[str]:
	"""Cancel the open putaway tasks of a cancelled receipt row; return where the finished ones put the goods."""
	filters = {
		"voucher_type": sle.voucher_type,
		"voucher_no": sle.voucher_no,
		"item_code": sle.item_code,
		"warehouse": sle.warehouse,
	}
	if sle.voucher_detail_no:
		filters["voucher_detail_no"] = sle.voucher_detail_no
	destinations = []
	for task in frappe.get_all("WMS Putaway Task", filters=filters, fields=["name", "status", "to_location"]):
		if task.status in ("Open", "In Progress"):
			frappe.db.set_value("WMS Putaway Task", task.name, "status", "Cancelled")
		elif task.status == "Done" and task.to_location:
			destinations.append(task.to_location)
	return destinations


def on_stock_reconciliation(doc, method=None):
	"""After an ERPNext Stock Reconciliation: WareFlow's cycle counts post location by location; one made in
	ERPNext brings the warehouse's location totals in line with ERPNext."""
	if doc.get("wms_cycle_count"):
		from ware_flow.utils import counting

		if method == "on_cancel":
			counting.reverse_posted(doc.wms_cycle_count, doc)
		else:
			counting.apply_posted(doc.wms_cycle_count, doc)
		return
	seen = set()
	for row in doc.items:
		if (row.item_code, row.warehouse) in seen or not wms_warehouse(row.warehouse):
			continue
		seen.add((row.item_code, row.warehouse))
		sync_item(row.warehouse, row.item_code, reference=("Stock Reconciliation", doc.name))


def sync_item(warehouse: str, item_code: str, reference=None, movement: str = "Adjustment") -> list[tuple]:
	"""Bring WareFlow's locations in line with ERPNext for one item: differences go to (or come from) the
	warehouse's unlocated-stock location. Returns [(batch_no, difference)]."""
	wh = wms_warehouse(warehouse)
	if not wh:
		return []
	wh = ensure_standard_locations(wh)
	theirs = erp.erpnext_stock(warehouse, item_code)
	ours: dict = {}
	for batch_no, qty in frappe.db.sql(
		"""select batch_no, sum(qty) from `tabWMS Location Stock`
		where warehouse = %s and item_code = %s group by batch_no""",
		(warehouse, item_code),
	):
		ours[batch_no or None] = flt(qty)
	if None in theirs and len(theirs) == 1 and len(ours) > 1:
		# ERPNext's batch figures didn't add up: compare totals only
		ours = {None: sum(ours.values())}
	changes = []
	for batch_no in sorted(set(theirs) | set(ours), key=lambda b: b or ""):
		diff = round(flt(theirs.get(batch_no)) - flt(ours.get(batch_no)), 6)
		if diff > EPS:
			post(
				wh.default_location,
				item_code,
				diff,
				batch_no,
				movement=movement,
				reference=reference,
				remarks=_("Matched to ERPNext"),
			)
		elif diff < -EPS:
			take(
				wh,
				item_code,
				-diff,
				batch_no,
				prefer=[wh.default_location],
				movement=movement,
				reference=reference,
				remarks=_("Matched to ERPNext"),
			)
		if abs(diff) > EPS:
			changes.append((batch_no, diff))
	return changes


def sync_warehouse(warehouse: str) -> dict:
	"""Match every item of a warehouse to ERPNext (used by Activate and by the discrepancy report)."""
	items = set(erp.items_in_stock(warehouse)) | set(
		frappe.get_all(
			"WMS Location Stock", filters={"warehouse": warehouse}, pluck="item_code", distinct=True
		)
	)
	changed = {}
	for item_code in sorted(items):
		diffs = sync_item(warehouse, item_code, reference=("WMS Warehouse", warehouse), movement="Opening")
		if diffs:
			changed[item_code] = diffs
	return changed


def validate_row_locations(doc, method=None):
	"""A location typed on an ERPNext stock document must belong to the row's warehouse and be usable."""
	if doc.doctype not in erp.ROW_DOCTYPE:
		return
	fields = ("wms_source_location", "s_warehouse"), ("wms_target_location", "t_warehouse")
	for row in doc.get("items") or []:
		pairs = fields if doc.doctype == "Stock Entry" else (("wms_location", "warehouse"),)
		for field, warehouse_field in pairs:
			location = row.get(field)
			if not location:
				continue
			loc = location_row(location)
			if not loc or loc.warehouse != row.get(warehouse_field):
				frappe.throw(
					_("Row {0}: location {1} is not in warehouse {2}.").format(
						row.idx, location, row.get(warehouse_field)
					)
				)
			if loc.status == "Blocked":
				frappe.throw(_("Row {0}: location {1} is blocked.").format(row.idx, location))


def on_batch_update(doc, method=None):
	if doc.has_value_changed("expiry_date"):
		frappe.db.sql(
			"update `tabWMS Location Stock` set expiry_date = %s where batch_no = %s",
			(doc.expiry_date, doc.name),
		)


# ---------------------------------------------------------------- warehouses
def ensure_standard_locations(wh):
	"""Create the receiving dock, packing area, unlocated-stock and quarantine locations of a WMS warehouse if
	they are missing. Returns the (refreshed) warehouse row."""
	missing = [f for f in STANDARD if not wh.get(f)]
	if not missing:
		return wh
	values = {}
	for field in missing:
		suffix, location_type, _label = STANDARD[field]
		code = f"{wh.code}-{suffix}"
		if not frappe.db.exists("WMS Location", code):
			x, _y = location_xy(None, None)
			doc = frappe.get_doc(
				{
					"doctype": "WMS Location",
					"location_code": code,
					"warehouse": wh.name,
					"location_type": location_type,
					"x": flt(wh.dock_x) if location_type in ("Receiving", "Packing") else x,
					"y": flt(wh.dock_y) if location_type in ("Receiving", "Packing") else -1.0,
					"pick_sequence": 0,
				}
			)
			doc.flags.ignore_permissions = True
			doc.insert()
		values[field] = code
	frappe.db.set_value("WMS Warehouse", wh.name, values)
	request_cache("warehouse").pop(wh.name, None)
	return wms_warehouse(wh.name, active_only=False)


def activate(warehouse: str, create_putaway: bool = False) -> dict:
	"""Start managing a warehouse: create its standard locations and bring its current ERPNext stock in, on the
	unlocated-stock location. Optionally create putaway tasks for that stock."""
	wh = wms_warehouse(warehouse, active_only=False)
	if not wh:
		frappe.throw(_("Create the WMS Warehouse for {0} first.").format(warehouse))
	frappe.db.set_value("WMS Warehouse", warehouse, "enabled", 1)
	frappe.db.set_value("Warehouse", warehouse, "wms_enabled", 1, update_modified=False)
	request_cache("warehouse").pop(warehouse, None)
	wh = ensure_standard_locations(wms_warehouse(warehouse))
	changed = sync_warehouse(warehouse)
	tasks = 0
	if create_putaway:
		from ware_flow.utils import putaway

		for r in frappe.get_all(
			"WMS Location Stock",
			filters={"location": wh.default_location, "qty": (">", 0)},
			fields=["item_code", "batch_no", "qty"],
		):
			tasks += len(putaway.create_tasks(warehouse, r.item_code, r.qty, r.batch_no, wh.default_location))
	if not wh.activated_on:
		frappe.db.set_value("WMS Warehouse", warehouse, "activated_on", now_datetime())
	return {"items": len(changed), "putaway_tasks": tasks}
