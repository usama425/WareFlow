"""Sample data: a small distribution centre run through WareFlow's real flows, so every page has something to
show. Needs ERPNext's setup wizard to have run (a company with its accounts)."""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, flt, now_datetime, nowdate

from ware_flow.utils import counting, layout, ledger, packing, picking, putaway
from ware_flow.utils.barcodes import gtin_check_digit
from ware_flow.utils.issues import raise_issue
from ware_flow.utils.settings import clear_cache
from ware_flow.utils.velocity import refresh_velocity, refresh_warehouse_stats

ITEMS = [
	# code, name, rate, (length, width, height cm), kg, case, storage class, batch expiry days, qty received
	("WF-TAPE", "Packing Tape 48mm", 1.8, (10, 10, 5), 0.25, 36, "General", None, 360),
	("WF-GLOVE", "Work Gloves (Pair)", 3.5, (25, 12, 3), 0.12, 24, "General", None, 240),
	("WF-BOLT", "M8 Bolts (Box of 100)", 6.0, (12, 8, 6), 0.9, 20, "General", None, 160),
	("WF-CABLE", "Cable Ties (Pack of 500)", 4.2, (20, 10, 4), 0.4, 25, "General", None, 150),
	("WF-DRILL", "Cordless Drill 18V", 89.0, (35, 30, 12), 2.3, 4, "General", None, 24),
	("WF-HELMET", "Safety Helmet", 12.5, (30, 25, 18), 0.45, 10, "General", None, 60),
	("WF-PAINT", "Floor Paint 5L", 32.0, (20, 20, 25), 6.2, 4, "Hazardous", None, 40),
	("WF-MILK", "UHT Milk 1L", 0.95, (7, 7, 20), 1.05, 12, "Chilled", 45, 288),
	("WF-JUICE", "Orange Juice 1L", 1.6, (7, 7, 20), 1.05, 12, "Chilled", 20, 144),
	("WF-BAR", "Protein Bar", 1.2, (12, 4, 2), 0.06, 48, "General", 120, 480),
]


def _company() -> str:
	company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
		"Company", {}, "name"
	)
	if not company:
		frappe.throw(_("Run the ERPNext setup wizard first: the sample data needs a company."))
	return company


def _leaf(doctype: str) -> str:
	return frappe.db.get_value(doctype, {"is_group": 0}, "name") or frappe.db.get_value(doctype, {}, "name")


def _ean(body: str) -> str:
	return body + str(gtin_check_digit(body))


def load() -> dict:
	frappe.flags.in_wms_demo = True
	try:
		return _load()
	finally:
		frappe.flags.in_wms_demo = False
		clear_cache()


def _load() -> dict:
	company = _company()
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"WareFlow DC - {abbr}"
	if frappe.db.exists("WMS Warehouse", name):
		frappe.throw(_("The sample warehouse {0} already exists.").format(name))
	if not frappe.db.exists("Warehouse", name):
		parent = frappe.db.get_value(
			"Warehouse", {"company": company, "is_group": 1}, "name", order_by="lft asc"
		)
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "WareFlow DC",
				"company": company,
				"parent_warehouse": parent,
			}
		).insert()
	code = (
		"DC1"
		if not frappe.db.exists("WMS Warehouse", {"code": "DC1"})
		else f"DC{frappe.db.count('WMS Warehouse') + 1}"
	)
	frappe.get_doc(
		{
			"doctype": "WMS Warehouse",
			"warehouse": name,
			"code": code,
			"dock_x": 0,
			"dock_y": -3,
			"aisle_pitch": 3,
			"bay_width": 1.2,
			"aisle_length": 10,
			"back_cross_aisle": 1,
		}
	).insert()
	zones = {}
	for zone_code, zone_name, zone_type, cls in (
		("A", "Fast Pick", "Pick", "General"),
		("B", "Reserve", "Storage", "General"),
		("C", "Cold Room", "Cold", "Chilled"),
		("H", "Hazardous Cage", "Hazardous", "Hazardous"),
	):
		zone = frappe.get_doc(
			{
				"doctype": "WMS Zone",
				"warehouse": name,
				"zone_code": zone_code,
				"zone_name": zone_name,
				"zone_type": zone_type,
				"storage_class": cls,
			}
		).insert()
		zones[zone_code] = zone.name
	layout.generate(
		name, "A-B", 1, 8, 1, 3, zone=zones["A"], pick_face_levels="1", max_volume=1.0, max_weight=400
	)
	layout.generate(name, "C-D", 1, 8, 1, 4, zone=zones["B"], max_volume=1.5, max_weight=800)
	layout.generate(name, "E", 1, 4, 1, 2, zone=zones["C"], max_volume=1.2, max_weight=600)
	layout.generate(name, "F", 1, 2, 1, 1, zone=zones["H"], max_volume=1.0, max_weight=500)
	clear_cache()
	ledger.activate(name)
	wh = frappe.get_doc("WMS Warehouse", name)
	station = (
		"Pack Bench 1" if not frappe.db.exists("WMS Pack Station", "Pack Bench 1") else f"Pack Bench {abbr}"
	)
	frappe.get_doc(
		{
			"doctype": "WMS Pack Station",
			"station_name": station,
			"warehouse": name,
			"packing_location": wh.packing_location,
			"default_carton_type": frappe.db.get_value("WMS Carton Type", {}, "name"),
		}
	).insert()
	for rule in (
		{
			"rule_name": f"Cold chain ({code})",
			"storage_class": "Chilled",
			"strategy": "Zone Fill",
			"target_zone": zones["C"],
			"priority": 1,
		},
		{
			"rule_name": f"Hazardous cage ({code})",
			"storage_class": "Hazardous",
			"strategy": "Zone Fill",
			"target_zone": zones["H"],
			"priority": 2,
		},
		{
			"rule_name": f"Fast movers to pick faces ({code})",
			"velocity_class": "A",
			"strategy": "Fixed Pick Face",
			"priority": 5,
		},
		{
			"rule_name": f"Big receipts to reserve ({code})",
			"min_qty": 100,
			"strategy": "Consolidate",
			"target_zone": zones["B"],
			"priority": 8,
		},
	):
		frappe.get_doc({"doctype": "WMS Putaway Rule", "warehouse": name, **rule}).insert()
	_items(code)
	_slots(code)
	_receive(company, name)
	tasks = frappe.get_all(
		"WMS Putaway Task",
		filters={"warehouse": name, "status": "Open"},
		fields=["name", "suggested_location"],
		order_by="creation asc",
	)
	done = 0
	for task in tasks[: max(len(tasks) - 3, 0)]:
		if task.suggested_location:
			putaway.complete(task.name, task.suggested_location)
			done += 1
	if not frappe.db.exists("WMS Operator", frappe.session.user):
		frappe.get_doc(
			{
				"doctype": "WMS Operator",
				"user": frappe.session.user,
				"equipment": "RF Scanner",
				"warehouses": [{"warehouse": name}],
			}
		).insert(ignore_permissions=True)
	orders = _orders(company, name)
	wave = picking.create_wave(
		name, orders[:3], pack_station=station, carrier=frappe.db.get_value("WMS Carrier", {}, "name")
	)
	picking.release(wave)
	shipped = _pick_and_pack(wave, station)
	# a small count in progress: five reserve locations that hold stock
	to_count = frappe.get_all(
		"WMS Location",
		filters={"warehouse": name, "zone": zones["B"], "qty_on_hand": (">", 0), "status": "Active"},
		pluck="name",
		order_by="pick_sequence asc",
		limit=5,
	) or frappe.get_all(
		"WMS Location", filters={"warehouse": name, "zone": zones["B"]}, pluck="name", limit=5
	)
	count = counting.create(name, "Locations", locations=to_count)
	counting.start(count)
	_appointments(name)
	first = frappe.db.get_value(
		"WMS Location", {"warehouse": name, "location_type": "Storage", "qty_on_hand": (">", 0)}, "name"
	)
	if first:
		item = frappe.db.get_value("WMS Location Stock", {"location": first}, "item_code")
		raise_issue(
			"Damaged",
			name,
			location=first,
			item_code=item,
			qty=2,
			description=_("Two units with crushed boxes (sample data)."),
			notify=False,
		)
	refresh_velocity()
	refresh_warehouse_stats(name)
	return {
		"warehouse": name,
		"locations": frappe.db.count("WMS Location", {"warehouse": name}),
		"putaways_done": done,
		"orders": len(orders),
		"wave": wave,
		"shipped": shipped,
		"count": count,
	}


def _items(code: str) -> None:
	group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	uom = "Nos" if frappe.db.exists("UOM", "Nos") else _leaf("UOM")
	for n, (item_code, item_name, rate, size, kg, case, cls, expiry_days, _qty) in enumerate(ITEMS):
		if not frappe.db.exists("Item", item_code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_name": item_name,
					"item_group": group,
					"stock_uom": uom,
					"is_stock_item": 1,
					"valuation_rate": rate,
					"standard_rate": round(rate * 1.6, 2),
					"weight_per_unit": kg,
					"weight_uom": "Kg" if frappe.db.exists("UOM", "Kg") else None,
					"has_batch_no": 1 if expiry_days else 0,
					"has_expiry_date": 1 if expiry_days else 0,
					"shelf_life_in_days": expiry_days or 0,
					"barcodes": [{"barcode": _ean(f"590123{n:06d}"), "barcode_type": "EAN"}],
				}
			).insert()
		if not frappe.db.exists("WMS Item Profile", item_code):
			frappe.get_doc(
				{
					"doctype": "WMS Item Profile",
					"item_code": item_code,
					"storage_class": cls,
					"unit_length": size[0],
					"unit_width": size[1],
					"unit_height": size[2],
					"unit_weight": kg,
					"case_qty": case,
				}
			).insert()
		if expiry_days:
			for suffix, days in (("A", expiry_days // 3), ("B", expiry_days)):
				batch_id = f"{item_code}-{suffix}{code}"
				if not frappe.db.exists("Batch", batch_id):
					frappe.get_doc(
						{
							"doctype": "Batch",
							"batch_id": batch_id,
							"item": item_code,
							"expiry_date": add_days(nowdate(), days),
						}
					).insert()


def _slots(code: str) -> None:
	"""Pick faces for the fast movers on level 1 of aisle A."""
	for n, item_code in enumerate(("WF-TAPE", "WF-GLOVE", "WF-BOLT", "WF-CABLE", "WF-BAR")):
		profile = frappe.get_doc("WMS Item Profile", item_code)
		face = f"{code}-A-{n + 1:02d}-1"
		if frappe.db.exists("WMS Location", face) and not profile.slots:
			profile.append(
				"slots", {"location": face, "min_qty": profile.case_qty, "max_qty": profile.case_qty * 3}
			)
			profile.velocity_class = "A"
			profile.save()


def _receive(company: str, warehouse: str) -> None:
	if not frappe.db.exists("Stock Entry Type", "Material Receipt"):
		frappe.get_doc(
			{"doctype": "Stock Entry Type", "name": "Material Receipt", "purpose": "Material Receipt"}
		).insert(ignore_permissions=True)
	se = frappe.new_doc("Stock Entry")
	se.update({"stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": company})
	for item_code, _name, rate, _size, _kg, _case, _cls, expiry_days, qty in ITEMS:
		batches = (
			frappe.get_all("Batch", filters={"item": item_code}, pluck="name", order_by="expiry_date asc")
			if expiry_days
			else [None]
		)
		for batch_no in batches:
			se.append(
				"items",
				{
					"item_code": item_code,
					"qty": qty / len(batches),
					"t_warehouse": warehouse,
					"basic_rate": rate,
					"batch_no": batch_no,
					"use_serial_batch_fields": 1 if batch_no else 0,
				},
			)
	se.insert()
	se.submit()


def _orders(company: str, warehouse: str) -> list[str]:
	customer = "WareFlow Demo Customer"
	if not frappe.db.exists("Customer", customer):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": customer,
				"customer_group": _leaf("Customer Group"),
				"territory": _leaf("Territory"),
			}
		).insert()
	baskets = [
		[("WF-TAPE", 24), ("WF-GLOVE", 12), ("WF-BOLT", 5)],
		[("WF-MILK", 24), ("WF-JUICE", 12), ("WF-BAR", 48)],
		[("WF-DRILL", 2), ("WF-HELMET", 4), ("WF-CABLE", 6), ("WF-TAPE", 12)],
		[("WF-PAINT", 6), ("WF-GLOVE", 24)],
		[("WF-BAR", 96), ("WF-MILK", 12)],
	]
	rates = {i[0]: round(i[2] * 1.6, 2) for i in ITEMS}
	names = []
	for n, basket in enumerate(baskets):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": customer,
				"company": company,
				"transaction_date": nowdate(),
				"delivery_date": add_days(nowdate(), n // 2),
				"items": [
					{
						"item_code": code,
						"qty": qty,
						"rate": rates[code],
						"warehouse": warehouse,
						"delivery_date": add_days(nowdate(), n // 2),
					}
					for code, qty in basket
				],
			}
		)
		so.insert()
		so.submit()
		names.append(so.name)
	return names


def _pick_and_pack(wave: str, station: str) -> str | None:
	"""Pick most of the wave (with one short pick), then pack the first order and ship it."""
	lines = frappe.get_all(
		"WMS Pick Line",
		filters={"parent": wave, "status": "Open"},
		fields=["name", "qty", "sales_order"],
		order_by="sequence asc",
	)
	first_order = lines[0].sales_order if lines else None
	others = [line for line in lines if line.sales_order != first_order]
	leave_open = {line.name for line in others[-2:]}
	short_one = others[-3].name if len(others) >= 3 else None
	for line in lines:
		if line.name in leave_open:
			continue
		short = line.name == short_one and flt(line.qty) > 1
		picking.confirm_pick(
			wave, line.name, flt(line.qty) - (1 if short else 0), short_reason="Not Enough" if short else None
		)
	if not first_order:
		return None
	frappe.db.savepoint("wms_demo_pack")
	try:
		name = packing.open_packing(first_order, wave, station)
		doc = frappe.get_doc("WMS Packing", name)
		for row in list(doc.items):
			packing.pack_item(name, row.item_code, row.qty, row.batch_no)
		packing.close_carton(name)
		return packing.complete(name)
	except Exception:
		# e.g. ERPNext refuses the Delivery Note on this site: the rest of the sample data is still useful
		frappe.db.rollback(save_point="wms_demo_pack")
		frappe.log_error(title="WareFlow sample data: packing the first order failed")
		return None


def _appointments(warehouse: str) -> None:
	doors = frappe.get_all(
		"WMS Location", filters={"warehouse": warehouse, "location_type": "Receiving"}, pluck="name"
	)
	start = add_to_date(now_datetime(), hours=2)
	frappe.get_doc(
		{
			"doctype": "WMS Dock Appointment",
			"warehouse": warehouse,
			"direction": "Inbound",
			"dock_door": doors[0] if doors else None,
			"scheduled_start": start,
			"scheduled_end": add_to_date(start, hours=1),
			"party_type": "Supplier",
			"party": frappe.db.get_value("Supplier", {}, "name"),
			"vehicle_no": "KDA 512X",
			"expected_pallets": 6,
		}
	).insert()
	start = add_to_date(now_datetime(), days=1)
	frappe.get_doc(
		{
			"doctype": "WMS Dock Appointment",
			"warehouse": warehouse,
			"direction": "Outbound",
			"dock_door": doors[0] if doors else None,
			"scheduled_start": start,
			"scheduled_end": add_to_date(start, minutes=45),
			"carrier": frappe.db.get_value("WMS Carrier", {}, "name"),
			"vehicle_no": "KCB 220T",
		}
	).insert()
