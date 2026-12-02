"""WareFlow Settings and per-warehouse configuration, cached for the request."""

import frappe
from frappe.utils import cint, flt

SETTINGS = "WareFlow Settings"


def get_settings():
	return frappe.get_cached_doc(SETTINGS)


def setting(fieldname: str, default=None):
	value = get_settings().get(fieldname)
	return default if value in (None, "") else value


def setting_int(fieldname: str, default: int = 0) -> int:
	value = get_settings().get(fieldname)
	return default if value in (None, "") else cint(value)


def setting_float(fieldname: str, default: float = 0.0) -> float:
	value = get_settings().get(fieldname)
	return default if value in (None, "") else flt(value)


def _cache() -> dict:
	if not hasattr(frappe.local, "wareflow_cache"):
		frappe.local.wareflow_cache = {}
	return frappe.local.wareflow_cache


def request_cache(key: str) -> dict:
	"""A dict that lives for the current request (or test), for lookups done many times."""
	return _cache().setdefault(key, {})


def clear_cache():
	if hasattr(frappe.local, "wareflow_cache"):
		del frappe.local.wareflow_cache


def wms_warehouse(warehouse: str | None, active_only: bool = True):
	"""The WMS Warehouse of an ERPNext warehouse, or None when WareFlow doesn't manage it."""
	if not warehouse:
		return None
	cache = _cache().setdefault("warehouse", {})
	if warehouse not in cache:
		cache[warehouse] = frappe.db.get_value("WMS Warehouse", warehouse, "*", as_dict=True)
	row = cache[warehouse]
	if row and active_only and not cint(row.enabled):
		return None
	return row


def strategy(warehouse_row, fieldname: str, default: str) -> str:
	"""A warehouse's own choice, or WareFlow Settings'."""
	return (warehouse_row or {}).get(fieldname) or setting(fieldname, default)


def packing_location(wave_row=None, warehouse_row=None) -> str | None:
	"""Where picked goods go: the wave's pack station, else the warehouse's packing area."""
	if wave_row and wave_row.get("pack_station"):
		location = frappe.db.get_value("WMS Pack Station", wave_row.pack_station, "packing_location")
		if location:
			return location
	return (warehouse_row or {}).get("packing_location")


def company_of(warehouse: str) -> str | None:
	return frappe.get_cached_value("Warehouse", warehouse, "company")
