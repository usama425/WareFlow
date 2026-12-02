"""Who sees which warehouse.

WMS managers, supervisors, inventory controllers and ERPNext stock managers see every warehouse. A user who is
only a WMS Operator sees the warehouses listed on their WMS Operator record: list views and reports are
filtered (permission_query_conditions) and single documents are checked (has_permission). Both return early
for everyone else, so the role permissions in the DocTypes still apply.
"""

import frappe
from frappe import _

from ware_flow.utils.settings import request_cache

MANAGER = "WMS Manager"
SUPERVISOR = "WMS Supervisor"
OPERATOR = "WMS Operator"
CONTROLLER = "WMS Inventory Controller"
WMS_ROLES = (MANAGER, SUPERVISOR, OPERATOR, CONTROLLER)
# see every warehouse
WIDE_ROLES = {"System Manager", MANAGER, SUPERVISOR, CONTROLLER, "Stock Manager"}
# may read every warehouse's WMS records: ERPNext's Stock User already sees every warehouse's stock (reading
# only: what they may do is still decided by WIDE_ROLES and the operator record)
READ_ALL_ROLES = WIDE_ROLES | {"Stock User"}


def roles(user: str | None = None) -> set:
	return set(frappe.get_roles(user or frappe.session.user))


def sees_all_warehouses(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(roles(user) & WIDE_ROLES)


def reads_all_warehouses(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(roles(user) & READ_ALL_ROLES)


def has_any_role(*names: str, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(set(names) & roles(user))


def require_role(*names: str):
	if not has_any_role("System Manager", MANAGER, *names):
		frappe.throw(_("You are not permitted to do this."), frappe.PermissionError)


def has_app_permission() -> bool:
	return has_any_role("System Manager", "Stock Manager", *WMS_ROLES)


def operator_warehouses(user: str | None = None) -> list[str]:
	user = user or frappe.session.user
	cache = request_cache("operator_warehouses")
	if user not in cache:
		cache[user] = (
			frappe.get_all(
				"WMS Operator Warehouse",
				filters={"parenttype": "WMS Operator", "parent": user},
				pluck="warehouse",
			)
			if frappe.db.get_value("WMS Operator", user, "active")
			else []
		)
	return cache[user]


def operator_flags(user: str | None = None) -> dict:
	user = user or frappe.session.user
	row = frappe.db.get_value(
		"WMS Operator",
		user,
		["active", "can_putaway", "can_pick", "can_pack", "can_move", "can_count"],
		as_dict=True,
	)
	if sees_all_warehouses(user):
		return frappe._dict(active=1, can_putaway=1, can_pick=1, can_pack=1, can_move=1, can_count=1)
	return row or frappe._dict()


def require_task(kind: str, user: str | None = None):
	"""kind: putaway, pick, pack, move or count."""
	flags = operator_flags(user)
	if not flags.get("active") or not flags.get(f"can_{kind}"):
		frappe.throw(
			_("Your operator profile doesn't allow {0} tasks.").format(_(kind)), frappe.PermissionError
		)


def can_access_warehouse(warehouse: str | None, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if sees_all_warehouses(user):
		return True
	return bool(warehouse) and warehouse in operator_warehouses(user)


def require_warehouse_access(warehouse: str | None, user: str | None = None):
	if not can_access_warehouse(warehouse, user):
		frappe.throw(_("You don't work in warehouse {0}.").format(warehouse), frappe.PermissionError)


def warehouse_condition(column: str, user: str | None = None) -> str:
	"""SQL to append to a report's where clause (empty for users who see every warehouse)."""
	user = user or frappe.session.user
	if reads_all_warehouses(user):
		return ""
	names = operator_warehouses(user)
	listed = ", ".join(frappe.db.escape(n) for n in names) or "''"
	return f" and {column} in ({listed})"


# ---------------------------------------------------------------- hooks
def _make(table: str, column: str = "warehouse"):
	"""A permission_query_conditions hook for a DocType with a warehouse column."""

	def query(user=None, doctype=None):
		user = user or frappe.session.user
		if reads_all_warehouses(user):
			return ""
		names = operator_warehouses(user)
		listed = ", ".join(frappe.db.escape(n) for n in names) or "''"
		return f"`tab{table}`.`{column}` in ({listed})"

	return query


location_query = _make("WMS Location")
zone_query = _make("WMS Zone")
location_stock_query = _make("WMS Location Stock")
stock_ledger_query = _make("WMS Stock Ledger")
putaway_task_query = _make("WMS Putaway Task")
move_task_query = _make("WMS Move Task")
pick_wave_query = _make("WMS Pick Wave")
packing_query = _make("WMS Packing")
cycle_count_query = _make("WMS Cycle Count")
dock_appointment_query = _make("WMS Dock Appointment")
exception_query = _make("WMS Exception")
handling_unit_query = _make("WMS Handling Unit")


def scan_log_query(user=None, doctype=None):
	user = user or frappe.session.user
	if sees_all_warehouses(user):
		return ""
	return f"`tabWMS Scan Log`.`user` = {frappe.db.escape(user)}"


def warehouse_permission(doc, ptype=None, user=None):
	"""Documents that belong to a warehouse. New ones are allowed here; role permissions still apply."""
	user = user or frappe.session.user
	if reads_all_warehouses(user):
		return True
	if doc.get("__islocal") or not doc.get("warehouse"):
		return True
	return doc.warehouse in operator_warehouses(user)


def scan_log_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	return sees_all_warehouses(user) or doc.get("user") == user
