"""What a scanned barcode is, and the scan log.

A scan is tried as, in order: a GS1 barcode (GTIN, batch, expiry, quantity), a location, a handling unit, a
WareFlow document (task, wave, count, packing), an item barcode (with its unit of measure, so a case barcode
counts a case), an item code, a batch and a Sales Order.
"""

import frappe
from frappe.utils import cint, now_datetime

from ware_flow.utils import erpnext as erp
from ware_flow.utils.barcodes import gs1_parse, gtin_forms
from ware_flow.utils.settings import setting_int

PREFIXES = {
	"PUT-": ("WMS Putaway Task", "Task"),
	"MOVE-": ("WMS Move Task", "Task"),
	"WAVE-": ("WMS Pick Wave", "Wave"),
	"CC-": ("WMS Cycle Count", "Count"),
	"PACK-": ("WMS Packing", "Order"),
}


def _item_by_barcode(code: str):
	for form in gtin_forms(code) if code.isdigit() else [code]:
		row = frappe.db.get_value(
			"Item Barcode", {"barcode": form, "parenttype": "Item"}, ["parent", "uom"], as_dict=True
		)
		if row:
			return row
	return None


def resolve(raw: str, warehouse: str | None = None) -> dict:
	"""{"kind", "value", ...} for a scan. kind is one of the Scan Log's "Read As" options."""
	text = (raw or "").strip()
	if not text:
		return {"kind": "Unknown", "value": ""}
	if setting_int("read_gs1", 1):
		gs1 = gs1_parse(text)
		if gs1 and (gs1.get("gtin") or gs1.get("sscc")):
			out = {
				"kind": "GS1",
				"value": gs1.get("gtin") or gs1.get("sscc"),
				"qty": gs1.get("qty"),
				"expiry": str(gs1["expiry"]) if gs1.get("expiry") else None,
				"sscc": gs1.get("sscc"),
			}
			match = _item_by_barcode(gs1["gtin"]) if gs1.get("gtin") else None
			if match:
				out["item_code"] = match.parent
				out["factor"] = erp.uom_factor(match.parent, match.uom)
			if gs1.get("batch") and out.get("item_code"):
				batch = frappe.db.get_value(
					"Batch", {"batch_id": gs1["batch"], "item": out["item_code"]}, "name"
				)
				out["batch_no"] = batch or None
				out["batch_text"] = gs1["batch"]
			return out
	for candidate in dict.fromkeys((text, text.upper())):
		loc = frappe.db.get_value(
			"WMS Location", candidate, ["name", "warehouse", "location_type", "status"], as_dict=True
		)
		if loc:
			return {
				"kind": "Location",
				"value": loc.name,
				"warehouse": loc.warehouse,
				"location_type": loc.location_type,
				"status": loc.status,
				"other_warehouse": bool(warehouse and loc.warehouse != warehouse),
			}
		if frappe.db.exists("WMS Handling Unit", candidate):
			return {"kind": "Handling Unit", "value": candidate}
		for prefix, (doctype, kind) in PREFIXES.items():
			if candidate.startswith(prefix) and frappe.db.exists(doctype, candidate):
				return {"kind": kind, "value": candidate, "doctype": doctype}
	match = _item_by_barcode(text)
	if match:
		return {
			"kind": "Item",
			"value": match.parent,
			"item_code": match.parent,
			"factor": erp.uom_factor(match.parent, match.uom),
		}
	if frappe.db.exists("Item", text):
		return {"kind": "Item", "value": text, "item_code": text, "factor": 1}
	batch = frappe.db.get_value("Batch", text, ["name", "item"], as_dict=True)
	if batch:
		return {
			"kind": "Batch",
			"value": batch.name,
			"item_code": batch.item,
			"batch_no": batch.name,
			"factor": 1,
		}
	if frappe.db.exists("Sales Order", text):
		return {"kind": "Order", "value": text, "doctype": "Sales Order"}
	return {"kind": "Unknown", "value": text}


def log(
	raw: str,
	mode: str,
	result: str,
	resolved: dict | None = None,
	message: str | None = None,
	reference: tuple | None = None,
	warehouse: str | None = None,
	latency_ms: int = 0,
	source: str | None = None,
) -> None:
	"""Every scan is kept, failed ones too (they are written after the failed work is rolled back)."""
	resolved = resolved or {}
	try:
		frappe.get_doc(
			{
				"doctype": "WMS Scan Log",
				"user": frappe.session.user,
				"warehouse": warehouse,
				"mode": mode if mode in ("Putaway", "Pick", "Move", "Count", "Pack", "Lookup") else "Lookup",
				"result": result,
				"raw": (raw or "")[:140],
				"resolved_type": resolved.get("kind") or "Unknown",
				"resolved_value": (resolved.get("value") or "")[:140] or None,
				"message": (message or "")[:1000] or None,
				"reference_type": reference[0] if reference else None,
				"reference_name": reference[1] if reference else None,
				"latency_ms": cint(latency_ms),
				"source": source if source in ("Scanner", "Camera", "Keyboard") else "Scanner",
				"device": (frappe.get_request_header("User-Agent") or "")[:140]
				if getattr(frappe.local, "request", None)
				else None,
			}
		).insert(ignore_permissions=True, ignore_links=True)
		if frappe.db.exists("WMS Operator", frappe.session.user):
			frappe.db.set_value(
				"WMS Operator", frappe.session.user, "last_scan_on", now_datetime(), update_modified=False
			)
	except Exception:
		frappe.log_error(title="WareFlow: could not write the scan log")


def item_barcodes(item_code: str) -> list[str]:
	return frappe.get_all(
		"Item Barcode", filters={"parent": item_code, "parenttype": "Item"}, pluck="barcode"
	)
