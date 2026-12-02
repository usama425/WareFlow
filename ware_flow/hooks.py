app_name = "ware_flow"
app_title = "WareFlow"
app_publisher = "Usama Abdullah"
app_description = "Warehouse management on ERPNext: bin locations with a location-level stock ledger, rule-based putaway, wave picking with optimised pick routes, scan-to-pack with Delivery Notes, blind cycle counts posted as Stock Reconciliations, replenishment, dock scheduling and a handheld scanner"
app_email = "uabdullah425@gmail.com"
app_license = "MIT"
required_apps = ["frappe", "erpnext"]

add_to_apps_screen = [
	{
		"name": "ware_flow",
		"logo": "/assets/ware_flow/images/wareflow-logo.svg",
		"title": "WareFlow",
		"route": "/desk/wareflow",
		"has_permission": "ware_flow.utils.permissions.has_app_permission",
	}
]

# Assets
app_include_css = "/assets/ware_flow/css/ware_flow.css"
app_include_js = "/assets/ware_flow/js/ware_flow.js"

# WareFlow buttons and information on ERPNext's forms
doctype_js = {
	"Sales Order": "public/js/sales_order.js",
	"Purchase Receipt": "public/js/purchase_receipt.js",
	"Delivery Note": "public/js/delivery_note.js",
	"Stock Entry": "public/js/stock_entry.js",
	"Warehouse": "public/js/warehouse.js",
	"Item": "public/js/item.js",
}

# Installation
after_install = "ware_flow.install.after_install"
after_migrate = "ware_flow.install.after_migrate"
before_uninstall = "ware_flow.install.before_uninstall"
before_tests = "ware_flow.install.before_tests"

# Operators only see their own warehouses (managers, supervisors, controllers and stock managers see all)
permission_query_conditions = {
	"WMS Location": "ware_flow.utils.permissions.location_query",
	"WMS Zone": "ware_flow.utils.permissions.zone_query",
	"WMS Location Stock": "ware_flow.utils.permissions.location_stock_query",
	"WMS Stock Ledger": "ware_flow.utils.permissions.stock_ledger_query",
	"WMS Putaway Task": "ware_flow.utils.permissions.putaway_task_query",
	"WMS Move Task": "ware_flow.utils.permissions.move_task_query",
	"WMS Pick Wave": "ware_flow.utils.permissions.pick_wave_query",
	"WMS Packing": "ware_flow.utils.permissions.packing_query",
	"WMS Cycle Count": "ware_flow.utils.permissions.cycle_count_query",
	"WMS Dock Appointment": "ware_flow.utils.permissions.dock_appointment_query",
	"WMS Exception": "ware_flow.utils.permissions.exception_query",
	"WMS Handling Unit": "ware_flow.utils.permissions.handling_unit_query",
	"WMS Scan Log": "ware_flow.utils.permissions.scan_log_query",
}

has_permission = {
	"WMS Location": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Zone": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Location Stock": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Stock Ledger": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Putaway Task": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Move Task": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Pick Wave": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Packing": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Cycle Count": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Dock Appointment": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Exception": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Handling Unit": "ware_flow.utils.permissions.warehouse_permission",
	"WMS Scan Log": "ware_flow.utils.permissions.scan_log_permission",
}

# The location sub-ledger follows ERPNext's stock ledger
doc_events = {
	"Stock Ledger Entry": {
		"on_submit": "ware_flow.utils.ledger.on_sle_submit",
	},
	"Stock Reconciliation": {
		"on_submit": "ware_flow.utils.ledger.on_stock_reconciliation",
		"on_cancel": "ware_flow.utils.ledger.on_stock_reconciliation",
	},
	"Purchase Receipt": {
		"validate": "ware_flow.utils.ledger.validate_row_locations",
	},
	"Purchase Invoice": {
		"validate": "ware_flow.utils.ledger.validate_row_locations",
	},
	"Sales Invoice": {
		"validate": "ware_flow.utils.ledger.validate_row_locations",
	},
	"Stock Entry": {
		"validate": "ware_flow.utils.ledger.validate_row_locations",
	},
	"Delivery Note": {
		"validate": "ware_flow.utils.ledger.validate_row_locations",
		"on_submit": "ware_flow.utils.packing.on_delivery_note_submit",
		"on_cancel": "ware_flow.utils.packing.on_delivery_note_cancel",
	},
	"Sales Order": {
		"on_cancel": "ware_flow.utils.picking.on_sales_order_cancel",
	},
	"Batch": {
		"on_update": "ware_flow.utils.ledger.on_batch_update",
	},
}

scheduler_events = {
	"cron": {
		# the morning digest for warehouse managers
		"0 7 * * *": ["ware_flow.tasks.send_daily_digest"],
	},
	"hourly": [
		"ware_flow.tasks.check_replenishment",
		"ware_flow.tasks.refresh_warehouse_stats",
		"ware_flow.tasks.alert_overdue_tasks",
		"ware_flow.tasks.mark_no_shows",
	],
	"daily": [
		"ware_flow.tasks.refresh_velocity",
		"ware_flow.tasks.plan_cycle_counts",
		"ware_flow.tasks.clean_scan_log",
	],
}

calendars = ["WMS Dock Appointment"]

jinja = {
	"methods": [
		"ware_flow.utils.jinja.wms_barcode",
		"ware_flow.utils.jinja.wms_company",
		"ware_flow.utils.jinja.wms_route",
	],
}

# Stock history stays when a location, item or batch it mentions is deleted
ignore_links_on_delete = ["WMS Stock Ledger", "WMS Scan Log"]
