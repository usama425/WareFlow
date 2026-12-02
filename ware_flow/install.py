import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from ware_flow.utils.erpnext import custom_fields

ROLES = ("WMS Manager", "WMS Supervisor", "WMS Operator", "WMS Inventory Controller")
EVERYONE = ROLES
OFFICE = ("WMS Manager", "WMS Supervisor")

# Read access to the ERPNext masters and documents WareFlow's roles work with. Packers need read on the Sales
# Order because WareFlow maps it to the Delivery Note it creates for them.
READ_ACCESS = {
	"Item": EVERYONE,
	"Item Group": EVERYONE,
	"Warehouse": EVERYONE,
	"Batch": EVERYONE,
	"UOM": EVERYONE,
	"Sales Order": EVERYONE,
	"Delivery Note": ("WMS Manager", "WMS Supervisor", "WMS Operator"),
	"Customer": OFFICE,
	"Supplier": OFFICE,
	"Purchase Order": OFFICE,
	"Purchase Receipt": (*OFFICE, "WMS Inventory Controller"),
	"Stock Reconciliation": ("WMS Manager", "WMS Inventory Controller"),
	"Stock Entry": ("WMS Manager", "WMS Inventory Controller"),
	"Company": ("WMS Manager", "WMS Inventory Controller"),
}

CARTONS = [
	# name, inside length, width, height (cm), max kg, tare kg
	("Small Box", 30, 20, 15, 10, 0.25),
	("Medium Box", 40, 30, 25, 20, 0.45),
	("Large Box", 60, 40, 40, 30, 0.9),
	("Euro Pallet", 120, 80, 150, 800, 25),
]

CARRIERS = [
	# name, collection time
	("Own Fleet", "15:00:00"),
	("Parcel Courier", "16:30:00"),
	("Freight Forwarder", "11:00:00"),
	("Customer Collection", None),
]


def after_install():
	create_roles()
	create_custom_fields(custom_fields(), update=True)
	grant_read_access()
	create_masters()
	setup_settings()
	frappe.db.commit()
	print(_("WareFlow installed. Open /desk/wareflow to set up your first warehouse."))


def after_migrate():
	create_roles()
	create_custom_fields(custom_fields(), update=True)


def before_tests():
	frappe.clear_cache()
	after_install()


def before_uninstall():
	for doctypes, fields in custom_fields().items():
		for doctype in doctypes if isinstance(doctypes, tuple) else (doctypes,):
			for field in fields:
				frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})
			frappe.clear_cache(doctype=doctype)


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def grant_read_access():
	"""Add read-only permission rules (Custom DocPerm) where a role has none yet. Never removes anything."""
	from frappe.permissions import add_permission

	for doctype, roles in READ_ACCESS.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		for role in roles:
			customised = frappe.db.exists("Custom DocPerm", {"parent": doctype})
			source = "Custom DocPerm" if customised else "DocPerm"
			if frappe.db.exists(source, {"parent": doctype, "role": role, "permlevel": 0}):
				continue
			frappe.db.savepoint("ware_flow_perm")
			try:
				add_permission(doctype, role, 0, "read")
			except Exception:
				frappe.db.rollback(save_point="ware_flow_perm")
				frappe.log_error(title=f"WareFlow: could not grant read on {doctype} to {role}")


def create_masters():
	for n, (name, length, width, height, max_weight, tare) in enumerate(CARTONS, start=1):
		if not frappe.db.exists("WMS Carton Type", name):
			frappe.get_doc(
				{
					"doctype": "WMS Carton Type",
					"carton_name": name,
					"inner_length": length,
					"inner_width": width,
					"inner_height": height,
					"max_weight": max_weight,
					"tare_weight": tare,
					"sort_order": n,
				}
			).insert(ignore_permissions=True)
	for name, pickup in CARRIERS:
		if not frappe.db.exists("WMS Carrier", name):
			frappe.get_doc({"doctype": "WMS Carrier", "carrier_name": name, "pickup_time": pickup}).insert(
				ignore_permissions=True
			)


def setup_settings():
	"""Fill WareFlow Settings from the DocType defaults."""
	settings = frappe.get_single("WareFlow Settings")
	for df in settings.meta.fields:
		if (
			df.default
			and df.fieldtype not in ("Section Break", "Column Break", "Tab Break")
			and settings.get(df.fieldname) in (None, "")
		):
			settings.set(df.fieldname, df.default)
	settings.default_carton_type = settings.default_carton_type or (
		"Medium Box" if frappe.db.exists("WMS Carton Type", "Medium Box") else None
	)
	settings.flags.ignore_mandatory = True
	settings.flags.ignore_permissions = True
	settings.save()
