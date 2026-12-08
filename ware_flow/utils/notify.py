"""Live updates for the WMS pages, desk notifications and the people to tell."""

import contextlib

import frappe

SUPERVISING = ("WMS Supervisor", "WMS Manager")


def publish(kind: str, warehouse: str | None = None, **data) -> None:
	"""Tell open WMS pages that something changed in a warehouse; they reload what they show. Only the kind of
	change and the warehouse are sent, never stock or names."""
	with contextlib.suppress(Exception):
		frappe.publish_realtime(
			"wms_update", {"kind": kind, "warehouse": warehouse, **data}, after_commit=True
		)


def users_with_roles(roles=SUPERVISING) -> list[str]:
	users = frappe.get_all(
		"Has Role", filters={"role": ("in", list(roles)), "parenttype": "User"}, pluck="parent", distinct=True
	)
	return [
		u
		for u in frappe.get_all("User", filters={"name": ("in", users or [""]), "enabled": 1}, pluck="name")
		if u not in ("Administrator", "Guest")
	]


def notify(
	users: list[str],
	subject: str,
	message: str | None = None,
	doctype: str | None = None,
	name: str | None = None,
) -> None:
	"""A Notification Log entry plus an instant pop-up in the desk (see public/js/ware_flow.js)."""
	users = [u for u in set(users or []) if u and u != "Guest"]
	if not users:
		return
	try:
		from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

		enqueue_create_notification(
			users,
			{
				"type": "Alert",
				"document_type": doctype,
				"document_name": name,
				"subject": subject,
				"email_content": message or subject,
				"from_user": frappe.session.user,
			},
		)
	except Exception:
		frappe.log_error(title="WareFlow: could not create a notification")
	for user in users:
		frappe.publish_realtime(
			"wms_alert", {"subject": subject, "doctype": doctype, "name": name}, user=user, after_commit=True
		)


def can_send_email() -> bool:
	return bool(frappe.conf.get("mail_server")) or bool(
		frappe.db.exists("Email Account", {"enable_outgoing": 1})
	)
