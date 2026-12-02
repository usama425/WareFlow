# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document


class WMSZone(Document):
	def autoname(self):
		self.zone_code = re.sub(r"[^A-Z0-9]", "", (self.zone_code or "").upper())
		self.name = f"{self._warehouse_code()}-{self.zone_code}"

	def _warehouse_code(self) -> str:
		code = frappe.db.get_value("WMS Warehouse", self.warehouse, "code")
		if not code:
			frappe.throw(_("Create the WMS Warehouse for {0} first.").format(self.warehouse))
		return code

	def validate(self):
		self.zone_code = re.sub(r"[^A-Z0-9]", "", (self.zone_code or "").upper())
		if not self.zone_code:
			frappe.throw(_("Give the zone a short code (e.g. A, COLD)."))
		self._warehouse_code()
		if not self.is_new() and self.has_value_changed("warehouse"):
			frappe.throw(_("A zone can't move to another warehouse."))
		self.zone_name = self.zone_name or self.zone_code
		self.color = self.color or {
			"Cold": "#4dabf7",
			"Frozen": "#748ffc",
			"Hazardous": "#ff6b6b",
			"Secure": "#845ef7",
			"Pick": "#51cf66",
			"Bulk": "#ffa94d",
			"Quarantine": "#e64980",
		}.get(self.zone_type, "#adb5bd")
		if not self.is_new() and self.has_value_changed("zone_code"):
			frappe.throw(_("The zone code is part of the zone's name and can't change."))
