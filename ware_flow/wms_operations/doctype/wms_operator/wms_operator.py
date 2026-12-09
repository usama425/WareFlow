# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from ware_flow.utils.permissions import WMS_ROLES
from ware_flow.utils.settings import request_cache


class WMSOperator(Document):
	def validate(self):
		user = frappe.db.get_value("User", self.user, ["enabled", "full_name", "user_type"], as_dict=True)
		if not user or not user.enabled:
			frappe.throw(_("{0} is not an active user.").format(self.user))
		if user.user_type != "System User":
			frappe.throw(_("{0} is a website user: operators need desk access.").format(self.user))
		self.operator_name = user.full_name or self.user
		seen = set()
		for row in self.warehouses:
			if row.warehouse in seen:
				frappe.throw(_("{0} is listed twice.").format(row.warehouse))
			seen.add(row.warehouse)
			if not frappe.db.exists("WMS Warehouse", row.warehouse):
				frappe.throw(_("{0} is not a WMS warehouse.").format(row.warehouse))
		if (
			self.last_location
			and self.warehouses
			and frappe.db.get_value("WMS Location", self.last_location, "warehouse") not in seen
		):
			self.last_location = None

	def on_update(self):
		request_cache("operator_warehouses").pop(self.user, None)
		if not set(frappe.get_roles(self.user)) & set(WMS_ROLES):
			frappe.msgprint(
				_(
					"{0} has no WareFlow role yet: give them the WMS Operator role so they can open the scanner."
				).format(self.operator_name),
				indicator="orange",
				alert=True,
			)
