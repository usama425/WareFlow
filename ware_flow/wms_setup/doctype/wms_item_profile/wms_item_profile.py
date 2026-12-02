# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WMSItemProfile(Document):
	def validate(self):
		dims = [flt(self.unit_length), flt(self.unit_width), flt(self.unit_height)]
		if any(d < 0 for d in dims) or flt(self.unit_weight) < 0:
			frappe.throw(_("Sizes and weight can't be negative."))
		if all(dims):
			# centimetres to cubic metres
			self.unit_volume = round(dims[0] * dims[1] * dims[2] / 1_000_000, 6)
		if flt(self.case_qty) < 0 or flt(self.pallet_qty) < 0:
			frappe.throw(_("Case and pallet quantities can't be negative."))
		if not flt(self.unit_weight):
			item = frappe.db.get_value(
				"Item", self.item_code, ["weight_per_unit", "weight_uom"], as_dict=True
			)
			if item and (item.weight_uom or "").lower() in ("kg", "kilogram", "kilograms"):
				self.unit_weight = flt(item.weight_per_unit)
		self.validate_slots()

	def validate_slots(self):
		seen = set()
		for row in self.slots:
			if row.location in seen:
				frappe.throw(_("Row {0}: {1} is listed twice.").format(row.idx, row.location))
			seen.add(row.location)
			loc = frappe.db.get_value("WMS Location", row.location, ["location_type", "status"], as_dict=True)
			if not loc:
				continue
			if loc.location_type != "Pick Face":
				frappe.throw(
					_("Row {0}: {1} is a {2} location; slots are pick faces.").format(
						row.idx, row.location, _(loc.location_type)
					)
				)
			if flt(row.min_qty) < 0 or flt(row.max_qty) < 0:
				frappe.throw(_("Row {0}: quantities can't be negative.").format(row.idx))
			if flt(row.max_qty) and flt(row.min_qty) >= flt(row.max_qty):
				frappe.throw(_("Row {0}: the minimum must be below the maximum.").format(row.idx))
			if row.is_active:
				other = frappe.db.get_value(
					"WMS Item Slot",
					{
						"location": row.location,
						"is_active": 1,
						"parenttype": "WMS Item Profile",
						"parent": ("!=", self.name),
					},
					"parent",
				)
				if other:
					frappe.throw(
						_("Row {0}: pick face {1} is already the slot of {2}.").format(
							row.idx, row.location, other
						)
					)
