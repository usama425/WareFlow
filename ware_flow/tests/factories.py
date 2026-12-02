"""Test data made through the documents themselves, so their validation and hooks run as in real use: a WMS
warehouse with two aisles of racking, items with sizes, stock received through ERPNext and Sales Orders."""

import frappe
from frappe.utils import add_days, flt, nowdate

from ware_flow import install
from ware_flow.utils import layout
from ware_flow.utils.settings import clear_cache

CODE = "WFT"
CUSTOMER = "_WareFlow Test Customer"
SETTINGS = {
	"auto_putaway": 1,
	"require_location_scan": 1,
	"require_item_scan": 0,
	"allow_putaway_override": 1,
	"pick_strategy": "FEFO",
	"allow_short_pick": 1,
	"count_on_short_pick": 1,
	"submit_delivery_notes": 1,
	"weigh_cartons": 0,
	"blind_counts": 1,
	"recount_on_variance": 1,
	"auto_post_counts": 1,
	"count_tolerance_percent": 0,
	"count_tolerance_value": 0,
	"auto_replenish": 0,
	"notify_exceptions": 0,
	"daily_digest": 0,
}


def reset_caches():
	clear_cache()
	frappe.clear_document_cache("WareFlow Settings", "WareFlow Settings")


def company() -> str | None:
	return frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
		"Company", {}, "name", order_by="creation asc"
	)


def setup():
	install.create_roles()
	install.create_masters()
	for key, value in SETTINGS.items():
		frappe.db.set_single_value("WareFlow Settings", key, value)
	reset_caches()


def settings(**values):
	for key, value in values.items():
		frappe.db.set_single_value("WareFlow Settings", key, value)
	reset_caches()


def warehouse(company_name: str, name: str = "_WareFlow Test DC") -> str:
	abbr = frappe.get_cached_value("Company", company_name, "abbr")
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Warehouse", full):
		parent = frappe.db.get_value(
			"Warehouse", {"company": company_name, "is_group": 1}, "name", order_by="lft asc"
		)
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": name,
				"company": company_name,
				"parent_warehouse": parent,
			}
		).insert()
	return full


def wms_warehouse(warehouse_name: str, code: str = CODE):
	"""Aisles A and B, bays 1-4, levels 1-2 (level 1 = pick faces), 1 m³ and 500 kg per location."""
	if not frappe.db.exists("WMS Warehouse", warehouse_name):
		frappe.get_doc(
			{
				"doctype": "WMS Warehouse",
				"warehouse": warehouse_name,
				"code": code,
				"aisle_length": 6,
				"back_cross_aisle": 1,
			}
		).insert()
		layout.generate(
			warehouse_name, "A-B", 1, 4, 1, 2, pick_face_levels="1", max_volume=1.0, max_weight=500
		)
	clear_cache()
	return frappe.get_doc("WMS Warehouse", warehouse_name)


def item(
	code: str,
	rate: float = 10.0,
	batch: bool = False,
	size=(10, 10, 10),
	weight: float = 1.0,
	case_qty: float = 0,
) -> str:
	if not frappe.db.exists("Item", code):
		group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
		uom = "Nos" if frappe.db.exists("UOM", "Nos") else frappe.db.get_value("UOM", {}, "name")
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 1,
				"valuation_rate": rate,
				"standard_rate": rate * 2,
				"has_batch_no": 1 if batch else 0,
				"has_expiry_date": 1 if batch else 0,
				"shelf_life_in_days": 365 if batch else 0,
			}
		).insert()
	if not frappe.db.exists("WMS Item Profile", code):
		frappe.get_doc(
			{
				"doctype": "WMS Item Profile",
				"item_code": code,
				"unit_length": size[0],
				"unit_width": size[1],
				"unit_height": size[2],
				"unit_weight": weight,
				"case_qty": case_qty,
			}
		).insert()
	return code


def batch(item_code: str, batch_id: str, expires_in_days: int) -> str:
	if not frappe.db.exists("Batch", batch_id):
		frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": batch_id,
				"item": item_code,
				"expiry_date": add_days(nowdate(), expires_in_days),
			}
		).insert()
	return batch_id


def stock_entry_type(purpose: str) -> str:
	if not frappe.db.exists("Stock Entry Type", purpose):
		frappe.get_doc({"doctype": "Stock Entry Type", "name": purpose, "purpose": purpose}).insert(
			ignore_permissions=True
		)
	return purpose


def receive(
	warehouse_name: str,
	item_code: str,
	qty: float,
	rate: float = 10.0,
	batch_no: str | None = None,
	location: str | None = None,
	submit: bool = True,
):
	"""A Material Receipt into the warehouse (to `location`, or the receiving dock when not given)."""
	company_name = frappe.get_cached_value("Warehouse", warehouse_name, "company")
	se = frappe.new_doc("Stock Entry")
	se.update(
		{
			"stock_entry_type": stock_entry_type("Material Receipt"),
			"purpose": "Material Receipt",
			"company": company_name,
		}
	)
	se.append(
		"items",
		{
			"item_code": item_code,
			"qty": qty,
			"t_warehouse": warehouse_name,
			"basic_rate": rate,
			"batch_no": batch_no,
			"use_serial_batch_fields": 1 if batch_no else 0,
			"wms_target_location": location,
		},
	)
	se.insert()
	if submit:
		se.submit()
	return se


def issue(
	warehouse_name: str, item_code: str, qty: float, batch_no: str | None = None, location: str | None = None
):
	company_name = frappe.get_cached_value("Warehouse", warehouse_name, "company")
	se = frappe.new_doc("Stock Entry")
	se.update(
		{
			"stock_entry_type": stock_entry_type("Material Issue"),
			"purpose": "Material Issue",
			"company": company_name,
		}
	)
	se.append(
		"items",
		{
			"item_code": item_code,
			"qty": qty,
			"s_warehouse": warehouse_name,
			"batch_no": batch_no,
			"use_serial_batch_fields": 1 if batch_no else 0,
			"wms_source_location": location,
		},
	)
	se.insert()
	se.submit()
	return se


def customer() -> str:
	if not frappe.db.exists("Customer", CUSTOMER):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": CUSTOMER,
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
			}
		).insert()
	return CUSTOMER


def sales_order(warehouse_name: str, lines: list[tuple], delivery_in_days: int = 0) -> str:
	company_name = frappe.get_cached_value("Warehouse", warehouse_name, "company")
	so = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"customer": customer(),
			"company": company_name,
			"transaction_date": nowdate(),
			"delivery_date": add_days(nowdate(), delivery_in_days),
			"items": [
				{
					"item_code": code,
					"qty": qty,
					"rate": 20,
					"warehouse": warehouse_name,
					"delivery_date": add_days(nowdate(), delivery_in_days),
				}
				for code, qty in lines
			],
		}
	)
	so.insert()
	so.submit()
	return so.name


def qty_at(location: str, item_code: str, batch_no: str | None = None) -> float:
	sql = "select coalesce(sum(qty), 0) from `tabWMS Location Stock` where location = %s and item_code = %s"
	args = [location, item_code]
	if batch_no:
		sql += " and batch_no = %s"
		args.append(batch_no)
	return flt(frappe.db.sql(sql, args)[0][0])


def erpnext_qty(warehouse_name: str, item_code: str) -> float:
	return flt(
		frappe.db.get_value("Bin", {"warehouse": warehouse_name, "item_code": item_code}, "actual_qty")
	)


def loc(aisle: str, bay: int, level: int, code: str = CODE) -> str:
	return f"{code}-{aisle}-{bay:02d}-{level}"
