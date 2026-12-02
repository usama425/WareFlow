# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class WMSPutawayRule(Document):
	def validate(self):
		if not frappe.db.exists("WMS Warehouse", self.warehouse):
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.warehouse))
		if self.strategy == "Zone Fill" and not self.target_zone:
			frappe.throw(_("Zone Fill needs the zone to fill."))
		if (
			self.target_zone
			and frappe.db.get_value("WMS Zone", self.target_zone, "warehouse") != self.warehouse
		):
			frappe.throw(_("Zone {0} is in another warehouse.").format(self.target_zone))
		if not 0 <= flt(self.max_fill_percent) <= 100:
			frappe.throw(_("The fill limit must be between 0 and 100%."))
		if flt(self.min_qty) < 0 or cint(self.expiry_within_days) < 0:
			frappe.throw(_("Quantities and days can't be negative."))
		self.summary = self.describe()

	def describe(self) -> str:
		when = []
		if self.item_code:
			when.append(_("item {0}").format(self.item_code))
		if self.item_group:
			when.append(_("group {0}").format(self.item_group))
		if self.storage_class:
			when.append(_("{0} goods").format(_(self.storage_class).lower()))
		if self.velocity_class:
			when.append(_("class {0} movers").format(self.velocity_class))
		if cint(self.expiry_within_days):
			when.append(_("expiring within {0} days").format(cint(self.expiry_within_days)))
		if flt(self.min_qty):
			when.append(_("receipts of {0} or more").format(flt(self.min_qty)))
		where = {
			"Consolidate": _("next to the same item, else the nearest location with room"),
			"Fixed Pick Face": _("to the item's pick face, then reserve"),
			"Nearest Empty": _("to the nearest empty location"),
			"Zone Fill": _("into zone {0}").format(self.target_zone),
		}.get(self.strategy, self.strategy)
		if self.target_zone and self.strategy != "Zone Fill":
			where += " " + _("in zone {0}").format(self.target_zone)
		if self.target_location_type:
			where += " (" + _("{0} locations").format(_(self.target_location_type).lower()) + ")"
		if flt(self.max_fill_percent):
			where += ", " + _("up to {0}% full").format(flt(self.max_fill_percent))
		return (_("For {0}").format(", ".join(when)) if when else _("For everything")) + ": " + where + "."
