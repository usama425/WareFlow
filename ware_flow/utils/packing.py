"""Packing: an order's picked goods are scanned into cartons, each carton is weighed and labelled, and the finished
order becomes an ERPNext Delivery Note that ships the goods from the packing area."""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from ware_flow.utils import erpnext as erp
from ware_flow.utils.calculations import EPS, expected_weight, suggest_cartons, weight_ok
from ware_flow.utils.notify import publish
from ware_flow.utils.settings import packing_location, setting, setting_float, setting_int, wms_warehouse


def wave_of(sales_order: str) -> str | None:
	rows = frappe.db.sql(
		"""select w.name from `tabWMS Wave Order` o join `tabWMS Pick Wave` w on w.name = o.parent
		where o.sales_order = %s and w.status in ('Picking', 'Picked', 'Packing') and o.status in ('Picked', 'Short', 'Allocated')
		order by w.creation desc limit 1""",
		sales_order,
	)
	return rows[0][0] if rows else None


def picked_lines(wave: str, sales_order: str) -> list:
	"""What was picked for an order in a wave and isn't packed yet: [(so_detail, item_code, batch_no, qty)]."""
	picked = frappe.db.sql(
		"""select so_detail, item_code, item_name, batch_no, sum(picked_qty) as qty from `tabWMS Pick Line`
		where parent = %s and parenttype = 'WMS Pick Wave' and sales_order = %s and picked_qty > 0
		group by so_detail, item_code, item_name, batch_no""",
		(wave, sales_order),
		as_dict=True,
	)
	packed = {}
	for r in frappe.db.sql(
		"""select i.so_detail, i.item_code, i.batch_no, sum(i.packed_qty) from `tabWMS Packing Item` i
		join `tabWMS Packing` p on p.name = i.parent
		where p.wave = %s and p.sales_order = %s and p.status in ('Packed', 'Shipped')
		group by i.so_detail, i.item_code, i.batch_no""",
		(wave, sales_order),
	):
		packed[(r[0], r[1], r[2] or None)] = flt(r[3])
	out = []
	for r in picked:
		left = flt(r.qty) - packed.get((r.so_detail, r.item_code, r.batch_no or None), 0)
		if left > EPS:
			r.qty = left
			out.append(r)
	return out


def open_packing(sales_order: str, wave: str | None = None, station: str | None = None) -> str:
	"""The order's packing in progress, or a new one with everything picked for it."""
	wave = wave or wave_of(sales_order)
	if not wave:
		frappe.throw(_("No wave has picked Sales Order {0}.").format(sales_order), title=_("Not Picked"))
	existing = frappe.db.get_value(
		"WMS Packing", {"sales_order": sales_order, "wave": wave, "status": "Packing"}
	)
	if existing:
		return existing
	lines = picked_lines(wave, sales_order)
	if not lines:
		frappe.throw(_("Nothing picked for {0} is waiting to be packed.").format(sales_order))
	wave_row = frappe.db.get_value(
		"WMS Pick Wave", wave, ["warehouse", "pack_station", "carrier", "status"], as_dict=True
	)
	so = frappe.db.get_value(
		"Sales Order",
		sales_order,
		["address_display", "shipping_address", "customer", "customer_name"],
		as_dict=True,
	)
	doc = frappe.get_doc(
		{
			"doctype": "WMS Packing",
			"sales_order": sales_order,
			"wave": wave,
			"warehouse": wave_row.warehouse,
			"pack_station": station or wave_row.pack_station,
			"carrier": wave_row.carrier,
			"customer": so.customer,
			"customer_name": so.customer_name,
			"shipping_address": frappe.utils.strip_html(
				(so.shipping_address or so.address_display or "").replace("<br>", "\n")
			),
			"started_on": now_datetime(),
			"packed_by": frappe.session.user,
			"items": [
				{
					"item_code": r.item_code,
					"item_name": r.item_name,
					"batch_no": r.batch_no,
					"qty": r.qty,
					"packed_qty": 0,
					"so_detail": r.so_detail,
				}
				for r in lines
			],
		}
	)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.insert()
	if wave_row.status in ("Picking", "Picked"):
		frappe.db.set_value("WMS Pick Wave", wave, "status", "Packing", update_modified=False)
	publish("pack", wave_row.warehouse)
	return doc.name


def _load(packing: str):
	doc = frappe.get_doc("WMS Packing", packing, for_update=True)
	if doc.status != "Packing":
		frappe.throw(_("Packing {0} is {1}.").format(doc.name, _(doc.status).lower()))
	return doc


def current_carton(doc) -> int:
	closed = {cint(p.carton_no) for p in doc.packages}
	used = {cint(i.carton_no) for i in doc.items if cint(i.carton_no)}
	open_ = sorted(used - closed)
	if open_:
		return open_[-1]
	return max(closed | used | {0}) + 1


def pack_item(
	packing: str, item_code: str, qty: float = 1, batch_no: str | None = None, carton_no: int | None = None
) -> dict:
	"""Put `qty` of an item into a carton (the open one unless another is named)."""
	doc = _load(packing)
	carton_no = cint(carton_no) or current_carton(doc)
	if carton_no in {cint(p.carton_no) for p in doc.packages}:
		frappe.throw(_("Carton {0} is closed.").format(carton_no))
	qty = flt(qty) or 1
	rows = [i for i in doc.items if i.item_code == item_code and (not batch_no or i.batch_no == batch_no)]
	if not rows:
		frappe.throw(_("{0} isn't on this order.").format(item_code), title=_("Wrong Item"))
	row = next(
		(i for i in rows if cint(i.carton_no) == carton_no and flt(i.packed_qty) < flt(i.qty) - EPS), None
	)
	row = row or next((i for i in rows if not flt(i.packed_qty) and flt(i.qty) > EPS), None)
	if not row:
		row = next((i for i in rows if flt(i.packed_qty) < flt(i.qty) - EPS), None)
		if not row:
			frappe.throw(_("All of {0} is packed.").format(item_code), title=_("Already Packed"))
		# part of this row is in another carton: split it so each row stays in one carton
		rest = flt(row.qty) - flt(row.packed_qty)
		row.qty = flt(row.packed_qty)
		row = doc.append(
			"items",
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"batch_no": row.batch_no,
				"so_detail": row.so_detail,
				"qty": rest,
				"packed_qty": 0,
			},
		)
	if flt(row.packed_qty) + qty > flt(row.qty) + EPS:
		frappe.throw(_("Only {0} more of {1} to pack.").format(flt(row.qty) - flt(row.packed_qty), item_code))
	row.packed_qty = flt(row.packed_qty) + qty
	row.carton_no = carton_no
	_totals(doc)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	return {
		"carton_no": carton_no,
		"item_code": item_code,
		"packed_qty": row.packed_qty,
		"qty": row.qty,
		"done": _all_packed(doc),
	}


def close_carton(
	packing: str,
	carton_no: int | None = None,
	carton_type: str | None = None,
	weight: float | None = None,
	tracking_no: str | None = None,
) -> dict:
	doc = _load(packing)
	carton_no = cint(carton_no) or current_carton(doc)
	inside = [i for i in doc.items if cint(i.carton_no) == carton_no and flt(i.packed_qty) > EPS]
	if not inside:
		frappe.throw(_("Carton {0} is empty.").format(carton_no))
	carton_type = carton_type or _station_carton(doc) or setting("default_carton_type")
	tare = flt(frappe.db.get_value("WMS Carton Type", carton_type, "tare_weight")) if carton_type else 0
	weights = frappe.get_all(
		"WMS Item Profile",
		filters={"name": ("in", [i.item_code for i in inside])},
		fields=["name", "unit_weight"],
	)
	unit = {w.name: flt(w.unit_weight) for w in weights}
	expected = expected_weight([(flt(i.packed_qty), unit.get(i.item_code, 0)) for i in inside], tare)
	if setting_int("weigh_cartons", 1) and weight in (None, "") and expected and not frappe.flags.in_wms_demo:
		frappe.throw(
			_("Weigh carton {0} (about {1} kg).").format(carton_no, expected), title=_("Weight Needed")
		)
	ok = weight_ok(
		expected,
		flt(weight) if weight not in (None, "") else None,
		setting_float("weight_tolerance_percent", 10),
	)
	existing = next((p for p in doc.packages if cint(p.carton_no) == carton_no), None)
	values = {
		"carton_no": carton_no,
		"carton_type": carton_type,
		"units": sum(flt(i.packed_qty) for i in inside),
		"expected_weight": expected,
		"weight": flt(weight) if weight not in (None, "") else expected,
		"weight_ok": 1 if ok else 0,
		"tracking_no": tracking_no,
	}
	if existing:
		existing.update(values)
	else:
		doc.append("packages", values)
	_totals(doc)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	if not ok:
		from ware_flow.utils.issues import raise_issue

		raise_issue(
			"Weight Mismatch",
			doc.warehouse,
			reference=("WMS Packing", doc.name),
			qty=flt(weight) - expected,
			description=_("Carton {0} weighs {1} kg; its contents should weigh about {2} kg.").format(
				carton_no, weight, expected
			),
		)
	return {"carton_no": carton_no, "expected_weight": expected, "weight_ok": ok}


def _station_carton(doc) -> str | None:
	return (
		frappe.db.get_value("WMS Pack Station", doc.pack_station, "default_carton_type")
		if doc.pack_station
		else None
	)


def _all_packed(doc) -> bool:
	return all(flt(i.packed_qty) >= flt(i.qty) - EPS for i in doc.items)


def _totals(doc) -> None:
	doc.total_qty = sum(flt(i.qty) for i in doc.items)
	doc.packed_qty = sum(flt(i.packed_qty) for i in doc.items)
	doc.total_cartons = len(doc.packages)
	doc.total_weight = sum(flt(p.weight) for p in doc.packages)


def suggestion(packing: str) -> list[dict]:
	"""Cartons that would take what is still to pack."""
	doc = frappe.get_doc("WMS Packing", packing)
	left = [i for i in doc.items if flt(i.qty) - flt(i.packed_qty) > EPS]
	sizes = {
		p.name: p
		for p in frappe.get_all(
			"WMS Item Profile",
			filters={"name": ("in", [i.item_code for i in left] or [""])},
			fields=["name", "unit_volume", "unit_weight"],
		)
	}
	lines = [
		{
			"key": i.item_code,
			"qty": flt(i.qty) - flt(i.packed_qty),
			"unit_volume": flt((sizes.get(i.item_code) or {}).get("unit_volume")),
			"unit_weight": flt((sizes.get(i.item_code) or {}).get("unit_weight")),
		}
		for i in left
	]
	cartons = [
		{"name": c.name, "volume": flt(c.inner_volume), "max_weight": flt(c.max_weight)}
		for c in frappe.get_all(
			"WMS Carton Type", filters={"is_active": 1}, fields=["name", "inner_volume", "max_weight"]
		)
	]
	return suggest_cartons(lines, cartons)


def complete(packing: str) -> str:
	"""Everything is packed: close the open carton, create the Delivery Note and free the tote."""
	doc = _load(packing)
	if not _all_packed(doc):
		frappe.throw(
			_("Pack every item first ({0} of {1} packed).").format(flt(doc.packed_qty), flt(doc.total_qty))
		)
	closed = {cint(p.carton_no) for p in doc.packages}
	for carton_no in sorted({cint(i.carton_no) for i in doc.items} - closed):
		doc.append(
			"packages",
			{
				"carton_no": carton_no,
				"units": sum(flt(i.packed_qty) for i in doc.items if cint(i.carton_no) == carton_no),
			},
		)
	_totals(doc)
	wave = frappe.db.get_value("WMS Pick Wave", doc.wave, ["name", "warehouse", "pack_station"], as_dict=True)
	wh = wms_warehouse(doc.warehouse)
	drop = packing_location(wave, wh) or wh.packing_location
	submit = bool(setting_int("submit_delivery_notes", 1))
	dn = erp.make_delivery_note(
		doc.sales_order,
		[{"so_detail": i.so_detail, "batch_no": i.batch_no, "stock_qty": i.packed_qty} for i in doc.items],
		drop,
		doc.name,
		submit=submit,
	)
	doc.update(
		{
			"delivery_note": dn,
			"status": "Shipped" if submit else "Packed",
			"completed_on": now_datetime(),
			"packed_by": frappe.session.user,
		}
	)
	doc.flags.ignore_permissions = doc.flags.wms_engine = True
	doc.save()
	_order_status(
		doc.wave, doc.sales_order, "Shipped" if submit else "Packed", packing=doc.name, delivery_note=dn
	)
	_free_totes(doc.wave, doc.sales_order)
	_finish_wave(doc.wave)
	publish("pack", doc.warehouse)
	return dn


def _order_status(wave: str, sales_order: str, status: str, **values) -> None:
	for name in frappe.get_all(
		"WMS Wave Order",
		filters={"parent": wave, "parenttype": "WMS Pick Wave", "sales_order": sales_order},
		pluck="name",
	):
		frappe.db.set_value("WMS Wave Order", name, {"status": status, **values}, update_modified=False)
	frappe.db.set_value("Sales Order", sales_order, "wms_status", status, update_modified=False)


def _free_totes(wave: str, sales_order: str) -> None:
	for tote in frappe.get_all(
		"WMS Handling Unit Item",
		filters={"parenttype": "WMS Handling Unit", "sales_order": sales_order},
		pluck="parent",
		distinct=True,
	):
		hu = frappe.get_doc("WMS Handling Unit", tote)
		if hu.wave != wave:
			continue
		hu.set("items", [i for i in hu.items if i.sales_order != sales_order])
		if not hu.items:
			hu.update({"status": "Empty", "wave": None, "sales_order": None})
		hu.flags.ignore_permissions = True
		hu.save()


def _finish_wave(wave: str) -> None:
	statuses = frappe.get_all(
		"WMS Wave Order", filters={"parent": wave, "parenttype": "WMS Pick Wave"}, pluck="status"
	)
	if statuses and all(s in ("Packed", "Shipped", "Cancelled") for s in statuses):
		frappe.db.set_value(
			"WMS Pick Wave",
			wave,
			{"status": "Completed", "completed_on": now_datetime()},
			update_modified=False,
		)


def on_delivery_note_submit(doc, method=None):
	if doc.get("wms_packing"):
		packing = frappe.db.get_value(
			"WMS Packing", doc.wms_packing, ["name", "wave", "sales_order"], as_dict=True
		)
		if packing:
			frappe.db.set_value("WMS Packing", packing.name, "status", "Shipped", update_modified=False)
			_order_status(packing.wave, packing.sales_order, "Shipped")


def on_delivery_note_cancel(doc, method=None):
	if doc.get("wms_packing"):
		packing = frappe.db.get_value(
			"WMS Packing", doc.wms_packing, ["name", "wave", "sales_order"], as_dict=True
		)
		if packing:
			frappe.db.set_value("WMS Packing", packing.name, "status", "Packed", update_modified=False)
			_order_status(packing.wave, packing.sales_order, "Packed")
