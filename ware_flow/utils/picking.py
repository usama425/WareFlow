"""Waves: choosing orders, allocating and reserving stock, routing the picks, confirming them and short picks."""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from ware_flow.utils import erpnext as erp
from ware_flow.utils import ledger
from ware_flow.utils.calculations import EPS, allocate, pick_minutes, plan_route
from ware_flow.utils.notify import publish
from ware_flow.utils.settings import packing_location, setting_int, strategy, wms_warehouse

OPEN_WAVES = ("Draft", "Released", "Picking", "Picked", "Packing")
PICKABLE = ("Pick Face", "Storage", "Bulk")


def _available_by_item(warehouse: str, items) -> dict:
	if not items:
		return {}
	rows = frappe.db.sql(
		"""select s.item_code, sum(s.qty - s.reserved_qty) from `tabWMS Location Stock` s
		join `tabWMS Location` l on l.name = s.location
		where s.warehouse = %(wh)s and s.item_code in %(items)s and l.status = 'Active'
			and l.location_type in %(types)s and (s.expiry_date is null or s.expiry_date >= %(today)s)
		group by s.item_code""",
		{"wh": warehouse, "items": tuple(items), "types": PICKABLE, "today": nowdate()},
	)
	return {r[0]: flt(r[1]) for r in rows}


def orders_in_open_waves() -> set:
	return set(
		frappe.db.sql_list(
			"""select o.sales_order from `tabWMS Wave Order` o join `tabWMS Pick Wave` w on w.name = o.parent
			where w.status in %s and o.status not in ('Cancelled', 'Shipped', 'Packed')""",
			(OPEN_WAVES,),
		)
	)


def candidates(warehouse: str, up_to=None, customer: str | None = None, limit: int = 100) -> list[dict]:
	"""Sales Orders with something left to ship from the warehouse that no open wave is picking, with whether the
	stock to pick them is in the locations."""
	conditions, args = "", {"wh": warehouse, "limit": cint(limit) or 100}
	if up_to:
		conditions += " and so.delivery_date <= %(up_to)s"
		args["up_to"] = getdate(up_to)
	if customer:
		conditions += " and so.customer = %(customer)s"
		args["customer"] = customer
	orders = frappe.db.sql(
		f"""select so.name, so.customer, so.customer_name, so.delivery_date, so.status
		from `tabSales Order` so
		where so.docstatus = 1 and so.status in ('To Deliver and Bill', 'To Deliver') and so.per_delivered < 100
			and exists (select 1 from `tabSales Order Item` soi where soi.parent = so.name
				and soi.warehouse = %(wh)s and soi.qty > soi.delivered_qty){conditions}
		order by so.delivery_date asc, so.name asc limit %(limit)s""",
		args,
		as_dict=True,
	)
	busy = orders_in_open_waves()
	orders = [o for o in orders if o.name not in busy]
	lines = {o.name: erp.pending_order_lines(o.name, warehouse) for o in orders}
	left = _available_by_item(warehouse, {line.item_code for rows in lines.values() for line in rows})
	out = []
	for o in orders:
		rows = lines[o.name]
		if not rows:
			continue
		covered = 0
		for line in rows:
			got = min(flt(line.pending), max(left.get(line.item_code, 0), 0))
			left[line.item_code] = left.get(line.item_code, 0) - got
			covered += 1 if got + EPS >= flt(line.pending) else 0
		o.update(
			lines=len(rows),
			qty=sum(flt(r.pending) for r in rows),
			readiness="Ready"
			if covered == len(rows)
			else "Partial"
			if covered or any(left.get(r.item_code, 0) > 0 for r in rows)
			else "No Stock",
		)
		out.append(o)
	return out


def create_wave(
	warehouse: str,
	orders: list[str],
	planned_date=None,
	pack_station: str | None = None,
	carrier: str | None = None,
	wave_type: str = "Batch",
	priority: str = "Normal",
	assigned_to: str | None = None,
) -> str:
	if not wms_warehouse(warehouse):
		frappe.throw(_("{0} is not a WMS warehouse.").format(warehouse))
	orders = list(dict.fromkeys(o for o in orders or [] if o))
	if not orders:
		frappe.throw(_("Choose the orders for the wave."))
	limit = setting_int("max_orders_per_wave", 25)
	if limit and len(orders) > limit:
		frappe.throw(_("A wave takes at most {0} orders.").format(limit))
	busy = orders_in_open_waves() & set(orders)
	if busy:
		frappe.throw(_("Already in an open wave: {0}").format(", ".join(sorted(busy))))
	wave = frappe.new_doc("WMS Pick Wave")
	wave.update(
		{
			"warehouse": warehouse,
			"planned_date": planned_date or nowdate(),
			"pack_station": pack_station,
			"carrier": carrier,
			"wave_type": wave_type or "Batch",
			"priority": priority or "Normal",
			"assigned_to": assigned_to,
		}
	)
	for name in orders:
		so = frappe.db.get_value(
			"Sales Order", name, ["customer", "customer_name", "delivery_date", "docstatus"], as_dict=True
		)
		if not so or so.docstatus != 1:
			frappe.throw(_("Sales Order {0} is not submitted.").format(name))
		rows = erp.pending_order_lines(name, warehouse)
		if not rows:
			frappe.throw(_("Nothing is left to ship from {0} on {1}.").format(warehouse, name))
		wave.append(
			"orders",
			{
				"sales_order": name,
				"customer": so.customer,
				"customer_name": so.customer_name,
				"delivery_date": so.delivery_date,
				"line_count": len(rows),
				"qty": sum(flt(r.pending) for r in rows),
			},
		)
	wave.insert()
	for name in orders:
		frappe.db.set_value(
			"Sales Order", name, {"wms_wave": wave.name, "wms_status": "In Wave"}, update_modified=False
		)
	publish("wave", warehouse)
	return wave.name


def release(wave_name: str) -> dict:
	"""Allocate stock to every order line (by the warehouse's pick strategy), reserve it, and put the picks in
	walking order."""
	wave = frappe.get_doc("WMS Pick Wave", wave_name, for_update=True)
	if wave.status != "Draft":
		frappe.throw(_("Wave {0} is already {1}.").format(wave.name, _(wave.status).lower()))
	wh = wms_warehouse(wave.warehouse)
	if not wh:
		frappe.throw(_("{0} is not an active WMS warehouse.").format(wave.warehouse))
	wh = ledger.ensure_standard_locations(wh)
	needs = [
		(order, line)
		for order in wave.orders
		for line in erp.pending_order_lines(order.sales_order, wave.warehouse)
	]
	items = tuple({line.item_code for _o, line in needs})
	if not items:
		frappe.throw(_("Nothing is left to ship on these orders."))
	stock = frappe.db.sql(
		"""select s.name, s.location, s.item_code, s.batch_no, s.qty, s.reserved_qty, s.expiry_date, s.first_in_on,
			l.location_type, l.pick_sequence, l.x, l.y
		from `tabWMS Location Stock` s join `tabWMS Location` l on l.name = s.location
		where s.warehouse = %(wh)s and s.item_code in %(items)s and l.status = 'Active'
			and l.location_type in %(types)s and s.qty > s.reserved_qty
		for update""",
		{"wh": wave.warehouse, "items": items, "types": PICKABLE},
		as_dict=True,
	)
	by_item: dict = {}
	for r in stock:
		by_item.setdefault(r.item_code, []).append(r)
	by_key = {r.name: r for r in stock}
	avail = {r.name: flt(r.qty) - flt(r.reserved_qty) for r in stock}
	pick_strategy = strategy(wh, "pick_strategy", "FEFO")
	lines, short_orders = [], set()
	for order, need in needs:
		rows = [
			{
				"key": r.name,
				"available": avail[r.name],
				"expiry_date": r.expiry_date,
				"first_in_on": r.first_in_on,
				"location_type": r.location_type,
				"pick_sequence": r.pick_sequence,
			}
			for r in by_item.get(need.item_code, [])
		]
		picks, short = allocate(flt(need.pending), rows, pick_strategy, nowdate())
		for key, qty in picks:
			avail[key] -= qty
			r = by_key[key]
			lines.append(
				{
					"location": r.location,
					"item_code": need.item_code,
					"item_name": need.item_name,
					"batch_no": r.batch_no,
					"qty": qty,
					"sales_order": order.sales_order,
					"so_detail": need.so_detail,
				}
			)
		if short > EPS:
			short_orders.add(order.sales_order)
	if not lines:
		frappe.throw(
			_("None of these orders' items are in the warehouse's locations."), title=_("Nothing to Pick")
		)
	limit = setting_int("max_lines_per_wave", 300)
	if limit and len(lines) > limit:
		frappe.throw(
			_("The wave needs {0} pick lines; the most is {1}. Take some orders out.").format(
				len(lines), limit
			)
		)
	route = _plan(wave, wh, lines)
	stop = {key: n + 1 for n, key in enumerate(route["order"])}
	lines.sort(key=lambda d: (stop[d["location"]], d["item_code"], d["sales_order"]))
	for d in lines:
		ledger.reserve(d["location"], d["item_code"], d["batch_no"], d["qty"])
	wave.set("lines", [])
	for d in lines:
		wave.append("lines", {**d, "sequence": stop[d["location"]], "status": "Open", "picked_qty": 0})
	for order in wave.orders:
		order.status = "Short" if order.sales_order in short_orders else "Allocated"
	total = sum(d["qty"] for d in lines)
	wave.update(
		{
			"status": "Released",
			"route_method": route["method"],
			"route_distance": route["distance"],
			"unoptimised_distance": route["naive_distance"],
			"distance_saved": route["saved_percent"],
			"estimated_minutes": pick_minutes(
				route["distance"], len(stop), flt(wh.walk_speed) or 1, flt(wh.seconds_per_pick) or 20
			),
			"route_json": json.dumps(route["path"]),
			"total_lines": len(lines),
			"total_qty": total,
			"picked_lines": 0,
			"picked_qty": 0,
			"short_lines": 0,
			"progress": 0,
			"released_on": now_datetime(),
			"released_by": frappe.session.user,
		}
	)
	wave.flags.wms_engine = True
	wave.save()
	for order in wave.orders:
		frappe.db.set_value(
			"Sales Order", order.sales_order, "wms_status", order.status, update_modified=False
		)
	try:
		from ware_flow.utils import emails

		emails.wave_released(wave)
	except Exception:
		frappe.log_error(title="WareFlow: wave email failed")
	publish("wave", wave.warehouse, wave=wave.name)
	return {
		"lines": len(lines),
		"distance": route["distance"],
		"saved": route["saved_percent"],
		"short_orders": sorted(short_orders),
	}


def _plan(wave, wh, lines: list[dict]) -> dict:
	"""Route over the distinct locations, from the dock to where the goods are dropped."""
	seen, stops = set(), []
	for d in lines:
		if d["location"] not in seen:
			seen.add(d["location"])
			loc = ledger.location_row(d["location"])
			stops.append({"key": d["location"], "x": flt(loc.x), "y": flt(loc.y)})
	start = (flt(wh.dock_x), flt(wh.dock_y))
	drop = ledger.location_row(packing_location(wave, wh) or wh.packing_location)
	end = (flt(drop.x), flt(drop.y)) if drop else start
	route = plan_route(
		stops,
		start,
		end,
		method=strategy(wh, "route_method", "Nearest Neighbour"),
		aisle_length=flt(wh.aisle_length) or 30,
		back_cross_aisle=bool(wh.back_cross_aisle),
	)
	xy = {s["key"]: (s["x"], s["y"]) for s in stops}
	route["path"] = {"start": start, "end": end, "stops": [[key, *xy[key]] for key in route["order"]]}
	return route


def next_line(wave_name: str):
	return frappe.db.sql(
		"""select l.name, l.sequence, l.location, l.item_code, l.item_name, l.batch_no, l.qty, l.sales_order, l.tote,
			s.expiry_date
		from `tabWMS Pick Line` l
		left join `tabWMS Location Stock` s on s.location = l.location and s.item_code = l.item_code
			and ifnull(s.batch_no, '') = ifnull(l.batch_no, '')
		where l.parent = %s and l.parenttype = 'WMS Pick Wave' and l.status = 'Open'
		order by l.sequence, l.idx limit 1""",
		wave_name,
		as_dict=True,
	)


def confirm_pick(
	wave_name: str,
	line_name: str,
	qty: float,
	*,
	location: str | None = None,
	item_code: str | None = None,
	batch_no: str | None = None,
	tote: str | None = None,
	short_reason: str | None = None,
) -> dict:
	"""A picker took `qty` of a line. Less than asked is a short pick: the rest is looked for elsewhere."""
	wave = frappe.db.get_value(
		"WMS Pick Wave",
		wave_name,
		["name", "warehouse", "status", "pack_station"],
		as_dict=True,
		for_update=True,
	)
	if not wave or wave.status not in ("Released", "Picking", "Packing"):
		frappe.throw(_("Wave {0} isn't being picked.").format(wave_name))
	rows = frappe.db.sql(
		"select * from `tabWMS Pick Line` where name = %s and parent = %s for update",
		(line_name, wave_name),
		as_dict=True,
	)
	if not rows:
		frappe.throw(_("Unknown pick line."))
	line = rows[0]
	if line.status != "Open":
		frappe.throw(_("This pick is already {0}.").format(_(line.status).lower()))
	if location and location != line.location:
		frappe.throw(
			_("Wrong location: this pick is in {0}.").format(line.location), title=_("Wrong Location")
		)
	if item_code and item_code != line.item_code:
		frappe.throw(_("Wrong item: pick {0}.").format(line.item_code), title=_("Wrong Item"))
	if batch_no and line.batch_no and batch_no != line.batch_no:
		frappe.throw(_("Wrong batch: pick batch {0}.").format(line.batch_no), title=_("Wrong Batch"))
	qty = flt(qty)
	if qty < 0 or qty > flt(line.qty) + EPS:
		frappe.throw(_("Pick between 0 and {0}.").format(flt(line.qty)))
	if qty < flt(line.qty) - EPS and not setting_int("allow_short_pick", 1):
		frappe.throw(_("Pick all {0}.").format(flt(line.qty)))
	wh = wms_warehouse(wave.warehouse)
	drop = packing_location(wave, wh) or ledger.ensure_standard_locations(wh).packing_location
	ledger.reserve(line.location, line.item_code, line.batch_no, -flt(line.qty))
	if qty > EPS:
		ledger.move(
			line.location,
			drop,
			line.item_code,
			qty,
			line.batch_no,
			movement="Pick",
			reference=("WMS Pick Wave", wave.name),
			remarks=line.sales_order,
		)
	status = "Picked" if qty >= flt(line.qty) - EPS else "Short"
	frappe.db.set_value(
		"WMS Pick Line",
		line.name,
		{
			"picked_qty": qty,
			"status": status,
			"picked_by": frappe.session.user,
			"picked_at": now_datetime(),
			"tote": tote or line.tote,
			"short_reason": short_reason if status == "Short" else None,
		},
	)
	if tote and qty > EPS:
		_into_tote(tote, wave, line, qty)
	if status == "Short":
		_handle_short(wave, line, flt(line.qty) - qty, short_reason)
	refresh(wave.name)
	try:
		from ware_flow.utils import replenishment

		replenishment.check_slot(line.location, line.item_code)
	except Exception:
		frappe.log_error(title="WareFlow: replenishment check failed")
	if frappe.db.exists("WMS Operator", frappe.session.user):
		frappe.db.set_value(
			"WMS Operator", frappe.session.user, "last_location", line.location, update_modified=False
		)
	publish("pick", wave.warehouse, wave=wave.name)
	following = next_line(wave.name)
	return {"status": status, "next": following[0] if following else None}


def _into_tote(tote: str, wave, line, qty: float) -> None:
	hu = frappe.get_doc("WMS Handling Unit", tote)
	hu.append(
		"items",
		{"item_code": line.item_code, "batch_no": line.batch_no, "qty": qty, "sales_order": line.sales_order},
	)
	hu.update(
		{
			"status": "In Use",
			"wave": wave.name,
			"warehouse": wave.warehouse,
			"current_location": packing_location(wave, wms_warehouse(wave.warehouse)),
		}
	)
	hu.flags.ignore_permissions = True
	hu.save()


def _handle_short(wave, line, missing: float, reason: str | None) -> None:
	"""Look for the missing quantity in other locations; what can't be found is an exception (and the location
	can be counted)."""
	rows = [
		r
		for r in ledger.stock_rows(wave.warehouse, line.item_code)
		if r.location != line.location and r.status == "Active" and r.location_type in PICKABLE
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
	wh = wms_warehouse(wave.warehouse)
	picks, still_short = allocate(missing, candidates, strategy(wh, "pick_strategy", "FEFO"), nowdate())
	by_key = {r.name: r for r in rows}
	last = frappe.db.sql(
		"select coalesce(max(sequence), 0), coalesce(max(idx), 0) from `tabWMS Pick Line` where parent = %s",
		wave.name,
	)[0]
	for n, (key, qty) in enumerate(picks, start=1):
		r = by_key[key]
		child = frappe.get_doc(
			{
				"doctype": "WMS Pick Line",
				"parent": wave.name,
				"parenttype": "WMS Pick Wave",
				"parentfield": "lines",
				"idx": cint(last[1]) + n,
				"sequence": cint(last[0]) + n,
				"location": r.location,
				"item_code": line.item_code,
				"item_name": line.item_name,
				"batch_no": r.batch_no,
				"qty": qty,
				"picked_qty": 0,
				"status": "Open",
				"sales_order": line.sales_order,
				"so_detail": line.so_detail,
			}
		)
		child.db_insert()
		ledger.reserve(r.location, line.item_code, r.batch_no, qty)
	from ware_flow.utils.issues import raise_issue

	raise_issue(
		"Short Pick",
		wave.warehouse,
		location=line.location,
		item_code=line.item_code,
		batch_no=line.batch_no,
		qty=missing,
		reference=("WMS Pick Wave", wave.name),
		count=bool(setting_int("count_on_short_pick", 1)),
		description=_("{0} of {1} not found ({2}).").format(
			missing, line.item_code, _(reason or "Not Enough")
		)
		+ (
			" " + _("{0} more will be picked from other locations.").format(missing - still_short)
			if picks
			else ""
		),
		notify=still_short > EPS,
	)


def refresh(wave_name: str) -> None:
	"""Totals, progress and statuses of a wave and its orders from its pick lines."""
	agg = frappe.db.sql(
		"""select count(*) as total, sum(status in ('Picked', 'Short')) as done, sum(status = 'Short') as short,
			sum(qty) as qty, sum(picked_qty) as picked
		from `tabWMS Pick Line` where parent = %s and parenttype = 'WMS Pick Wave' and status != 'Cancelled'""",
		wave_name,
		as_dict=True,
	)[0]
	wave = frappe.db.get_value("WMS Pick Wave", wave_name, ["status", "picked_on"], as_dict=True)
	values = {
		"total_lines": cint(agg.total),
		"picked_lines": cint(agg.done),
		"short_lines": cint(agg.short),
		"total_qty": flt(agg.qty),
		"picked_qty": flt(agg.picked),
		"progress": round(flt(agg.picked) / flt(agg.qty) * 100, 1) if flt(agg.qty) else 0,
	}
	if wave.status in ("Released", "Picking"):
		if cint(agg.total) and cint(agg.done) == cint(agg.total):
			values.update(status="Picked", picked_on=now_datetime())
		elif cint(agg.done):
			values["status"] = "Picking"
	frappe.db.set_value("WMS Pick Wave", wave_name, values, update_modified=False)
	for order in frappe.get_all(
		"WMS Wave Order",
		filters={"parent": wave_name, "parenttype": "WMS Pick Wave"},
		fields=["name", "sales_order", "status"],
	):
		if order.status not in ("Allocated", "Short"):
			continue
		left = frappe.db.count(
			"WMS Pick Line",
			{
				"parent": wave_name,
				"parenttype": "WMS Pick Wave",
				"sales_order": order.sales_order,
				"status": "Open",
			},
		)
		if not left:
			frappe.db.set_value("WMS Wave Order", order.name, "status", "Picked", update_modified=False)
			frappe.db.set_value(
				"Sales Order", order.sales_order, "wms_status", "Picked", update_modified=False
			)


def cancel(wave_name: str) -> None:
	"""Release what the wave reserved. Goods already picked stay at the drop location until moved back."""
	wave = frappe.get_doc("WMS Pick Wave", wave_name, for_update=True)
	if wave.status in ("Completed", "Cancelled"):
		frappe.throw(_("Wave {0} is {1}.").format(wave.name, _(wave.status).lower()))
	for line in wave.lines:
		if line.status == "Open":
			ledger.reserve(line.location, line.item_code, line.batch_no, -flt(line.qty))
			line.status = "Cancelled"
	for order in wave.orders:
		if order.status not in ("Packed", "Shipped"):
			order.status = "Cancelled"
			frappe.db.set_value(
				"Sales Order",
				order.sales_order,
				{"wms_status": None, "wms_wave": None},
				update_modified=False,
			)
	wave.status = "Cancelled"
	wave.flags.wms_engine = True
	wave.save()
	publish("wave", wave.warehouse, wave=wave.name)


def on_sales_order_cancel(doc, method=None):
	"""A cancelled Sales Order frees the stock reserved for it in open waves."""
	for wave_name in frappe.db.sql_list(
		"""select distinct o.parent from `tabWMS Wave Order` o join `tabWMS Pick Wave` w on w.name = o.parent
		where o.sales_order = %s and w.status in %s""",
		(doc.name, OPEN_WAVES),
	):
		for line in frappe.get_all(
			"WMS Pick Line",
			filters={
				"parent": wave_name,
				"parenttype": "WMS Pick Wave",
				"sales_order": doc.name,
				"status": "Open",
			},
			fields=["name", "location", "item_code", "batch_no", "qty"],
		):
			ledger.reserve(line.location, line.item_code, line.batch_no, -flt(line.qty))
			frappe.db.set_value("WMS Pick Line", line.name, "status", "Cancelled")
		frappe.db.sql(
			"update `tabWMS Wave Order` set status = 'Cancelled' where parent = %s and sales_order = %s",
			(wave_name, doc.name),
		)
		refresh(wave_name)
