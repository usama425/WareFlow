# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from ware_flow.utils.ledger import STANDARD
from ware_flow.utils.settings import clear_cache

LAYOUT_DEFAULTS = {
	"aisle_pitch": 3.0,
	"bay_width": 1.2,
	"aisle_length": 30.0,
	"walk_speed": 1.0,
	"seconds_per_pick": 20.0,
}


class WMSWarehouse(Document):
	def validate(self):
		row = frappe.db.get_value("Warehouse", self.warehouse, ["is_group", "company"], as_dict=True)
		if not row:
			frappe.throw(_("Warehouse {0} does not exist.").format(self.warehouse))
		if cint(row.is_group):
			frappe.throw(
				_("{0} is a group warehouse: WareFlow manages warehouses that hold stock.").format(
					self.warehouse
				)
			)
		self.company = row.company
		self.code = re.sub(r"[^A-Z0-9]", "", (self.code or "").upper())
		if not self.code:
			frappe.throw(_("Give the warehouse a short code (e.g. DC1); it starts every location code."))
		if len(self.code) > 6:
			frappe.throw(_("Keep the code to 6 letters or digits."))
		other = frappe.db.get_value("WMS Warehouse", {"code": self.code, "name": ("!=", self.name)})
		if other:
			frappe.throw(_("Code {0} is already used by {1}.").format(self.code, other))
		if (
			not self.is_new()
			and self.has_value_changed("code")
			and frappe.db.exists("WMS Location", {"warehouse": self.name})
		):
			frappe.throw(_("The code is part of every location code: it can't change once locations exist."))
		for field, default in LAYOUT_DEFAULTS.items():
			if flt(self.get(field)) <= 0:
				self.set(field, default)
		for field, (_suffix, location_type, _label) in STANDARD.items():
			location = self.get(field)
			if not location:
				continue
			loc = frappe.db.get_value("WMS Location", location, ["warehouse", "location_type"], as_dict=True)
			if not loc or loc.warehouse != self.name:
				frappe.throw(_("{0} is not a location of this warehouse.").format(location))
			if field != "default_location" and loc.location_type != location_type:
				frappe.throw(
					_("{0} must be a {1} location.").format(_(self.meta.get_label(field)), _(location_type))
				)

	def on_update(self):
		clear_cache()
		changed = self.has_value_changed("enabled")
		if cint(self.enabled) and (changed or not self.activated_on):
			# start (or resume) managing the warehouse: standard locations, and ERPNext's stock brought in
			from ware_flow.utils.ledger import activate

			result = activate(self.name)
			clear_cache()
			self.reload()
			if result.get("items"):
				frappe.msgprint(
					_(
						"{0} item(s) of ERPNext stock were brought in on {1}; put them away from the WareFlow scanner."
					).format(result["items"], self.default_location),
					alert=True,
				)
		elif changed and frappe.db.exists("Warehouse", self.warehouse):
			frappe.db.set_value("Warehouse", self.warehouse, "wms_enabled", 0, update_modified=False)

	def on_trash(self):
		if frappe.db.exists("WMS Location Stock", {"warehouse": self.name}) or frappe.db.exists(
			"WMS Stock Ledger", {"warehouse": self.name}
		):
			frappe.throw(_("WareFlow has stock history for this warehouse: disable it instead."))
		frappe.db.set_value("WMS Warehouse", self.name, {f: None for f in STANDARD}, update_modified=False)
		for doctype in ("WMS Pack Station", "WMS Putaway Rule", "WMS Location", "WMS Zone"):
			for name in frappe.get_all(doctype, filters={"warehouse": self.name}, pluck="name"):
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		if frappe.db.exists("Warehouse", self.warehouse):
			frappe.db.set_value("Warehouse", self.warehouse, "wms_enabled", 0, update_modified=False)
		clear_cache()
