# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from ware_flow.utils.calculations import build_location_code, location_xy, walk_sequence
from ware_flow.utils.settings import request_cache


class WMSLocation(Document):
	def autoname(self):
		self.set_code()
		self.name = self.location_code

	def set_code(self):
		code = (self.location_code or "").strip().upper()
		if not code:
			wh_code = frappe.db.get_value("WMS Warehouse", self.warehouse, "code")
			if not wh_code:
				frappe.throw(_("Create the WMS Warehouse for {0} first.").format(self.warehouse))
			if not self.aisle:
				frappe.throw(_("Give a location code, or the aisle and bay to build one."))
			code = build_location_code(wh_code, self.aisle, self.bay, self.level, self.position)
		if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-_.]*", code):
			frappe.throw(_("Location codes use letters, digits and - _ . only: {0}").format(code))
		self.location_code = code

	def validate(self):
		if self.is_new():
			self.set_code()
		elif self.location_code != self.name:
			self.location_code = self.name
		wh = frappe.db.get_value(
			"WMS Warehouse", self.warehouse, ["name", "aisle_pitch", "bay_width"], as_dict=True
		)
		if not wh:
			frappe.throw(_("{0} is not a WMS warehouse.").format(self.warehouse))
		if not self.is_new() and self.has_value_changed("warehouse"):
			frappe.throw(_("A location can't move to another warehouse."))
		if self.zone and frappe.db.get_value("WMS Zone", self.zone, "warehouse") != self.warehouse:
			frappe.throw(_("Zone {0} is in another warehouse.").format(self.zone))
		self.aisle = (self.aisle or "").strip().upper() or None
		if self.aisle and not flt(self.x) and not flt(self.y):
			self.x, self.y = location_xy(
				self.aisle, self.bay, flt(wh.aisle_pitch) or 3, flt(wh.bay_width) or 1.2
			)
		if self.aisle and not cint(self.pick_sequence):
			self.pick_sequence = walk_sequence(self.aisle, self.bay, self.level, self.position)
		for field in ("max_volume", "max_weight", "max_items"):
			if flt(self.get(field)) < 0:
				frappe.throw(_("{0} can't be negative.").format(_(self.meta.get_label(field))))
		if self.status == "Blocked" and not self.block_reason:
			frappe.throw(_("Say why the location is blocked."))
		if self.status != "Blocked":
			self.block_reason = None
		if (
			not self.is_new()
			and self.has_value_changed("location_type")
			and frappe.db.exists("WMS Location Stock", {"location": self.name})
		):
			frappe.msgprint(
				_(
					"The location holds stock; its new type changes where WareFlow picks from and puts away to."
				),
				alert=True,
			)

	def on_update(self):
		request_cache("location").pop(self.name, None)
		if not self.is_new() and self.has_value_changed("zone"):
			frappe.db.sql(
				"update `tabWMS Location Stock` set zone = %s where location = %s", (self.zone, self.name)
			)

	def on_trash(self):
		if frappe.db.exists("WMS Location Stock", {"location": self.name}):
			frappe.throw(
				_("Location {0} holds stock: move it out or block the location instead.").format(self.name)
			)
		request_cache("location").pop(self.name, None)
