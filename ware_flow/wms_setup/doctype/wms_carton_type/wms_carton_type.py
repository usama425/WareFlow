# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WMSCartonType(Document):
	def validate(self):
		dims = [flt(self.inner_length), flt(self.inner_width), flt(self.inner_height)]
		if any(d <= 0 for d in dims):
			frappe.throw(_("Give the carton's inside length, width and height in centimetres."))
		self.inner_volume = round(dims[0] * dims[1] * dims[2] / 1_000_000, 6)
		if flt(self.max_weight) < 0 or flt(self.tare_weight) < 0:
			frappe.throw(_("Weights can't be negative."))
