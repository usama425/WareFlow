"""Everything WareFlow reads from or writes to ERPNext, working the same on ERPNext 14, 15 and 16.

ERPNext 15 moved batch and serial numbers into Serial and Batch Bundles; ERPNext 14 keeps the batch on the stock
ledger entry and the document row. The helpers here hide that difference.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate, nowtime

from ware_flow.utils.settings import request_cache

# the row DocType of each voucher type, which carries WareFlow's location fields
ROW_DOCTYPE = {
	"Purchase Receipt": "Purchase Receipt Item",
	"Purchase Invoice": "Purchase Invoice Item",
	"Delivery Note": "Delivery Note Item",
	"Sales Invoice": "Sales Invoice Item",
	"Stock Entry": "Stock Entry Detail",
}


def _has_column(doctype: str, column: str) -> bool:
	cache = request_cache("columns")
	key = (doctype, column)
	if key not in cache:
		cache[key] = frappe.db.has_column(doctype, column)
	return cache[key]


def uses_bundles() -> bool:
	"""True on ERPNext 15 and later."""
	return _has_column("Stock Ledger Entry", "serial_and_batch_bundle")


def is_batch_item(item_code: str) -> bool:
	return bool(frappe.get_cached_value("Item", item_code, "has_batch_no"))


def is_stock_item(item_code: str) -> bool:
	return bool(frappe.get_cached_value("Item", item_code, "is_stock_item"))


def batch_expiry(batch_no: str | None):
	if not batch_no:
		return None
	return frappe.get_cached_value("Batch", batch_no, "expiry_date")


def sle_batches(sle) -> list[tuple[str | None, float]]:
	"""[(batch_no, signed qty)] of a stock ledger entry: from its Serial and Batch Bundle on ERPNext 15+, from
	its batch_no on ERPNext 14 (and for entries without a bundle)."""
	qty = flt(sle.actual_qty)
	bundle = sle.get("serial_and_batch_bundle") if uses_bundles() else None
	if bundle:
		rows = frappe.db.sql(
			"""select batch_no, sum(abs(qty)) from `tabSerial and Batch Entry`
			where parent = %s group by batch_no""",
			bundle,
		)
		total = sum(flt(r[1]) for r in rows)
		if rows and abs(total - abs(qty)) < 0.0001:
			sign = 1 if qty > 0 else -1
			return [(r[0] or None, sign * flt(r[1])) for r in rows]
	return [(sle.get("batch_no") or None, qty)]


def erpnext_stock(warehouse: str, item_code: str) -> dict:
	"""ERPNext's stock of an item in a warehouse: {batch_no or None: qty}. Per batch only when the batch figures
	add up to the warehouse balance; otherwise one total under None."""
	total = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))
	if not is_batch_item(item_code):
		return {None: total} if abs(total) > 1e-9 else {}
	args = {"item": item_code, "wh": warehouse}
	if uses_bundles():
		rows = frappe.db.sql(
			"""select sle.batch_no, sum(sle.actual_qty) from `tabStock Ledger Entry` sle
			where sle.is_cancelled = 0 and sle.item_code = %(item)s and sle.warehouse = %(wh)s
			and ifnull(sle.serial_and_batch_bundle, '') = '' group by sle.batch_no""",
			args,
		)
		rows += frappe.db.sql(
			"""select sbe.batch_no, sum(sbe.qty) from `tabStock Ledger Entry` sle
			join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
			where sle.is_cancelled = 0 and sle.item_code = %(item)s and sle.warehouse = %(wh)s
			and ifnull(sle.serial_and_batch_bundle, '') != '' group by sbe.batch_no""",
			args,
		)
	else:
		rows = frappe.db.sql(
			"""select batch_no, sum(actual_qty) from `tabStock Ledger Entry`
			where is_cancelled = 0 and item_code = %(item)s and warehouse = %(wh)s group by batch_no""",
			args,
		)
	out: dict = {}
	for batch_no, qty in rows:
		out[batch_no or None] = out.get(batch_no or None, 0.0) + flt(qty)
	out = {b: round(q, 6) for b, q in out.items() if abs(q) > 1e-9}
	if abs(sum(out.values()) - total) > 0.001:
		return {None: total} if abs(total) > 1e-9 else {}
	return out


def items_in_stock(warehouse: str) -> list[str]:
	return frappe.get_all(
		"Bin",
		filters={"warehouse": warehouse, "actual_qty": ("!=", 0)},
		pluck="item_code",
		order_by="item_code",
	)


def valuation_rate(item_code: str, warehouse: str | None = None) -> float:
	rate = 0.0
	if warehouse:
		rate = flt(
			frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "valuation_rate")
		)
	return rate or flt(frappe.get_cached_value("Item", item_code, "valuation_rate"))


def row_location(sle) -> str | None:
	"""The WMS location written on the voucher row of a stock ledger entry, if any."""
	child = ROW_DOCTYPE.get(sle.voucher_type)
	if not child or not sle.get("voucher_detail_no"):
		return None
	if child == "Stock Entry Detail":
		field = "wms_target_location" if flt(sle.actual_qty) > 0 else "wms_source_location"
	else:
		field = "wms_location"
	if not _has_column(child, field):
		return None
	return frappe.db.get_value(child, sle.voucher_detail_no, field)


def stock_entry_purpose(name: str) -> str | None:
	cache = request_cache("se_purpose")
	if name not in cache:
		cache[name] = frappe.db.get_value("Stock Entry", name, "purpose")
	return cache[name]


def uom_factor(item_code: str, uom: str | None) -> float:
	if not uom or uom == frappe.get_cached_value("Item", item_code, "stock_uom"):
		return 1.0
	factor = frappe.db.get_value(
		"UOM Conversion Detail", {"parent": item_code, "parenttype": "Item", "uom": uom}, "conversion_factor"
	)
	return flt(factor) or 1.0


def pending_order_lines(sales_order: str, warehouse: str) -> list:
	"""Sales Order rows still to deliver from a warehouse, in stock units."""
	rows = frappe.db.sql(
		"""select soi.name as so_detail, soi.item_code, soi.item_name, soi.idx,
			(soi.qty - soi.delivered_qty) * soi.conversion_factor as pending, soi.conversion_factor
		from `tabSales Order Item` soi
		join `tabItem` item on item.name = soi.item_code
		where soi.parent = %s and soi.warehouse = %s and item.is_stock_item = 1
			and soi.qty > soi.delivered_qty
		order by soi.idx""",
		(sales_order, warehouse),
		as_dict=True,
	)
	return [r for r in rows if flt(r.pending) > 1e-9]


def make_delivery_note(
	sales_order: str, rows: list[dict], location: str, packing: str, submit: bool = True
) -> str:
	"""A Delivery Note for what was packed: rows [{"so_detail", "batch_no", "stock_qty"}]. Each row leaves from
	`location` (the packing area), so WareFlow takes the stock from there when ERPNext posts it."""
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note as map_order

	wanted: dict = {}
	for r in rows:
		if flt(r.get("stock_qty")) > 1e-9:
			wanted.setdefault(r["so_detail"], []).append((r.get("batch_no"), flt(r["stock_qty"])))
	# the packer may not be allowed to create Delivery Notes in ERPNext: WareFlow creates it for them (they need
	# read access on the Sales Order, which WareFlow's roles get at install)
	target = frappe.new_doc("Delivery Note")
	target.flags.ignore_permissions = True
	dn = map_order(sales_order, target)
	dn.flags.ignore_permissions = True
	items = []
	skip = {
		"name",
		"idx",
		"parent",
		"parentfield",
		"parenttype",
		"serial_and_batch_bundle",
		"creation",
		"modified",
	}
	for row in dn.items:
		for batch_no, stock_qty in wanted.pop(row.so_detail, []):
			values = {k: v for k, v in row.as_dict().items() if k not in skip}
			factor = flt(row.conversion_factor) or 1.0
			values.update(
				qty=stock_qty / factor,
				stock_qty=stock_qty,
				batch_no=batch_no,
				use_serial_batch_fields=1 if batch_no else 0,
				wms_location=location,
			)
			items.append(values)
	if wanted:
		frappe.throw(_("Some packed lines are no longer open on Sales Order {0}.").format(sales_order))
	dn.set("items", [])
	for values in items:
		dn.append("items", values)
	dn.wms_packing = packing
	dn.run_method("calculate_taxes_and_totals")
	dn.flags.ignore_permissions = True
	dn.insert()
	if submit:
		dn.submit()
	return dn.name


def make_stock_reconciliation(company: str, rows: list[dict], cycle_count: str) -> str:
	"""Post counted quantities: rows [{"item_code", "warehouse", "batch_no", "qty", "valuation_rate"}]."""
	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = company
	sr.purpose = "Stock Reconciliation"
	sr.set_posting_time = 1
	sr.posting_date = nowdate()
	sr.posting_time = nowtime()
	sr.expense_account = frappe.get_cached_value("Company", company, "stock_adjustment_account")
	sr.cost_center = frappe.get_cached_value("Company", company, "cost_center")
	sr.wms_cycle_count = cycle_count
	for r in rows:
		rate = flt(r.get("valuation_rate"))
		sr.append(
			"items",
			{
				"item_code": r["item_code"],
				"warehouse": r["warehouse"],
				"qty": max(flt(r["qty"]), 0),
				"valuation_rate": rate,
				"allow_zero_valuation_rate": 0 if rate else 1,
				"batch_no": r.get("batch_no"),
				"use_serial_batch_fields": 1 if r.get("batch_no") else 0,
			},
		)
	sr.flags.ignore_permissions = True
	sr.insert()
	sr.submit()
	return sr.name


def custom_fields() -> dict:
	"""Fields WareFlow adds to ERPNext documents (created on install and on every migrate)."""
	location = {"fieldtype": "Link", "options": "WMS Location", "no_copy": 1}
	ro = {"read_only": 1, "no_copy": 1}
	return {
		("Purchase Receipt Item", "Purchase Invoice Item"): [
			{
				"fieldname": "wms_location",
				"label": "WMS Location",
				"insert_after": "warehouse",
				"description": "Empty = the receiving dock, with a putaway task.",
				**location,
			}
		],
		("Delivery Note Item", "Sales Invoice Item"): [
			{
				"fieldname": "wms_location",
				"label": "WMS Location",
				"insert_after": "warehouse",
				"description": "Where the goods leave from. Empty = WareFlow picks the stock (FEFO).",
				**location,
			}
		],
		"Stock Entry Detail": [
			{
				"fieldname": "wms_source_location",
				"label": "From WMS Location",
				"insert_after": "s_warehouse",
				**location,
			},
			{
				"fieldname": "wms_target_location",
				"label": "To WMS Location",
				"insert_after": "t_warehouse",
				**location,
			},
		],
		"Delivery Note": [
			{
				"fieldname": "wms_packing",
				"label": "WMS Packing",
				"fieldtype": "Link",
				"options": "WMS Packing",
				"insert_after": "set_warehouse",
				**ro,
			}
		],
		"Stock Reconciliation": [
			{
				"fieldname": "wms_cycle_count",
				"label": "WMS Cycle Count",
				"fieldtype": "Link",
				"options": "WMS Cycle Count",
				"insert_after": "purpose",
				**ro,
			}
		],
		"Sales Order": [
			{
				"fieldname": "wms_status",
				"label": "Warehouse Status",
				"fieldtype": "Data",
				"insert_after": "delivery_date",
				"in_standard_filter": 1,
				**ro,
			},
			{
				"fieldname": "wms_wave",
				"label": "Pick Wave",
				"fieldtype": "Link",
				"options": "WMS Pick Wave",
				"insert_after": "wms_status",
				**ro,
			},
		],
		"Warehouse": [
			{
				"fieldname": "wms_enabled",
				"label": "Managed by WareFlow",
				"fieldtype": "Check",
				"insert_after": "warehouse_type",
				**ro,
			}
		],
	}
