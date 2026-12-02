# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class WMSStockLedger(Document):
	"""One movement of stock at a location. Written by WareFlow only, and never changed afterwards."""

	def on_update(self):
		if not self.flags.ignore_permissions and self.get_doc_before_save():
			frappe.throw(_("Stock ledger entries can't be changed."))

	def on_trash(self):
		if not frappe.flags.in_uninstall:
			frappe.throw(_("Stock ledger entries can't be deleted."))
