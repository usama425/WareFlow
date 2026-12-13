"""WareFlow's emails. A failed email never stops the action that sent it."""

import frappe
from frappe import _
from frappe.utils import add_days, get_url, get_url_to_form, nowdate

from ware_flow.utils.notify import can_send_email, users_with_roles
from ware_flow.utils.settings import setting_int


def _send(recipients, subject: str, template: str, args: dict, reference: tuple | None = None) -> bool:
	recipients = [r for r in dict.fromkeys(recipients or []) if r and r not in ("Administrator", "Guest")]
	if not recipients or not can_send_email() or frappe.flags.in_test:
		return False
	try:
		frappe.sendmail(
			recipients=recipients,
			subject=subject,
			template=template,
			args={"site_url": get_url(), **args},
			reference_doctype=reference[0] if reference else None,
			reference_name=reference[1] if reference else None,
			delayed=True,
		)
	except Exception:
		frappe.log_error(title=f"WareFlow: could not send {template}")
		return False
	else:
		return True


def link(doctype: str, name: str) -> str:
	# the desk lives at /app on Frappe 14 and 15 and at /desk on 16: Frappe builds the right address
	return get_url_to_form(doctype, name)


def exception(doc) -> bool:
	if not setting_int("notify_exceptions", 1):
		return False
	return _send(
		users_with_roles(),
		_("{0} at {1}").format(_(doc.exception_type), doc.location or doc.warehouse),
		"wms_exception",
		{"doc": doc, "link": link("WMS Exception", doc.name)},
		("WMS Exception", doc.name),
	)


def count_approval(doc) -> bool:
	return _send(
		users_with_roles(("WMS Inventory Controller", "WMS Manager")),
		_("Cycle count {0} needs approval").format(doc.name),
		"wms_count_approval",
		{
			"doc": doc,
			"lines": [r for r in doc.lines if abs(r.variance or 0) > 0],
			"link": link("WMS Cycle Count", doc.name),
		},
		("WMS Cycle Count", doc.name),
	)


def wave_released(doc) -> bool:
	recipients = [doc.assigned_to] if doc.assigned_to else users_with_roles(("WMS Supervisor",))
	return _send(
		recipients,
		_("Wave {0} is ready to pick").format(doc.name),
		"wms_wave_released",
		{"doc": doc, "link": link("WMS Pick Wave", doc.name)},
		("WMS Pick Wave", doc.name),
	)


def dock_appointment(doc) -> bool:
	if not doc.contact_email:
		return False
	return _send(
		[doc.contact_email],
		_("Delivery slot confirmed: {0}").format(frappe.utils.format_datetime(doc.scheduled_start)),
		"wms_dock_appointment",
		{"doc": doc, "warehouse": frappe.db.get_value("Warehouse", doc.warehouse, "warehouse_name")},
		("WMS Dock Appointment", doc.name),
	)


def daily_digest(warehouses: list[dict]) -> bool:
	if not setting_int("daily_digest", 1) or not warehouses:
		return False
	return _send(
		users_with_roles(("WMS Manager",)),
		_("Warehouse digest for {0}").format(frappe.utils.formatdate(add_days(nowdate(), -1))),
		"wms_daily_digest",
		{"warehouses": warehouses, "date": add_days(nowdate(), -1)},
	)
