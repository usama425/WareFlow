"""Small helpers shared by WareFlow's script reports."""

import frappe
from frappe.utils import add_days, getdate, nowdate

from ware_flow.utils.permissions import warehouse_condition


def conditions(filters, mapping: dict, warehouse_column: str | None = None) -> tuple[str, dict]:
	"""SQL conditions and values for the filters that are set. mapping: {filter: column}; a column ending in
	" like" is matched with LIKE."""
	parts, values = [], {}
	for key, column in mapping.items():
		value = filters.get(key)
		if value in (None, ""):
			continue
		if column.endswith(" like"):
			parts.append(f"{column[:-5]} like %({key})s")
			values[key] = f"%{value}%"
		else:
			parts.append(f"{column} = %({key})s")
			values[key] = value
	sql = "".join(f" and {p}" for p in parts)
	if warehouse_column:
		sql += warehouse_condition(warehouse_column)
	return sql, values


def period(filters, days: int = 30):
	"""The from/to dates of a report (the last `days` days when not given), as datetimes covering whole days."""
	to_date = getdate(filters.get("to_date") or nowdate())
	from_date = getdate(filters.get("from_date") or add_days(to_date, -days))
	if from_date > to_date:
		from_date, to_date = to_date, from_date
	return from_date, to_date, f"{from_date} 00:00:00", f"{to_date} 23:59:59.999999"


def pct(part, whole, digits: int = 1):
	return round(part / whole * 100, digits) if whole else None


def require_filters(filters, *names):
	missing = [n for n in names if not filters.get(n)]
	if missing:
		frappe.throw(
			frappe._("Choose the {0} first.").format(", ".join(frappe._(frappe.unscrub(n)) for n in missing))
		)
