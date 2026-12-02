# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class WMSPackStation(Document):
	def validate(self):
		if not frappe.db.exists("WMS Warehouse", self.warehouse):
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.warehouse))
		loc = frappe.db.get_value(
			"WMS Location", self.packing_location, ["warehouse", "location_type"], as_dict=True
		)
		if not loc or loc.warehouse != self.warehouse:
			frappe.throw(_("{0} is not a location of {1}.").format(self.packing_location, self.warehouse))
		if loc.location_type not in ("Packing", "Staging"):
			frappe.throw(_("Picked goods are dropped at the station: choose a packing or staging location."))
		if self.default_carton_type and not frappe.db.get_value(
			"WMS Carton Type", self.default_carton_type, "is_active"
		):
			frappe.throw(_("Carton type {0} is not active.").format(self.default_carton_type))
