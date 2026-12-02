# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WMSPutawayTask(Document):
	def validate(self):
		if flt(self.qty) <= 0:
			frappe.throw(_("The quantity must be more than 0."))
		for field in ("from_location", "suggested_location", "to_location"):
			location = self.get(field)
			if location and frappe.db.get_value("WMS Location", location, "warehouse") != self.warehouse:
				frappe.throw(_("{0} is not a location of {1}.").format(location, self.warehouse))
		if self.assigned_to and not frappe.db.exists("User", {"name": self.assigned_to, "enabled": 1}):
			frappe.throw(_("{0} is not an active user.").format(self.assigned_to))

	def on_trash(self):
		if self.status == "Done":
			frappe.throw(_("A finished putaway is part of the stock history and can't be deleted."))
