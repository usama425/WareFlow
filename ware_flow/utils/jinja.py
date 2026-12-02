"""Helpers for WareFlow's print formats and emails."""

import frappe

from ware_flow.utils.barcodes import code128_svg, svg_data_uri


def wms_barcode(value, module: float = 2.0, height: float = 50.0, show_text: int = 1) -> str:
	"""A Code 128 barcode as an image source (SVG data URI) for <img src="...">."""
	if not value:
		return ""
	try:
		return svg_data_uri(code128_svg(str(value), module=module, height=height, show_text=bool(show_text)))
	except ValueError:
		return ""


def wms_company(warehouse: str | None = None) -> frappe._dict:
	"""The company of a warehouse, for letterheads on labels and lists."""
	company = (
		frappe.get_cached_value("Warehouse", warehouse, "company") if warehouse else None
	) or frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		return frappe._dict(name="", logo=None)
	return frappe._dict(name=company, logo=frappe.get_cached_value("Company", company, "company_logo"))


def wms_route(wave: str) -> list:
	"""The stops of a wave in walking order: [{"sequence", "location", "lines"}]."""
	rows = frappe.get_all(
		"WMS Pick Line",
		filters={"parent": wave, "parenttype": "WMS Pick Wave", "status": ("!=", "Cancelled")},
		fields=[
			"sequence",
			"location",
			"item_code",
			"item_name",
			"batch_no",
			"qty",
			"picked_qty",
			"sales_order",
			"status",
		],
		order_by="sequence asc, idx asc",
	)
	stops: list = []
	for r in rows:
		if not stops or stops[-1]["location"] != r.location:
			stops.append({"sequence": r.sequence, "location": r.location, "lines": []})
		stops[-1]["lines"].append(r)
	return stops
