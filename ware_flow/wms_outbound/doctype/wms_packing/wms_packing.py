# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from ware_flow.utils.guard import keep_system_values

SYSTEM_FIELDS = (
	"status",
	"sales_order",
	"wave",
	"warehouse",
	"delivery_note",
	"total_qty",
	"packed_qty",
	"total_cartons",
	"total_weight",
	"started_on",
	"completed_on",
)


class WMSPacking(Document):
	def validate(self):
		keep_system_values(self, ("items", "packages"), SYSTEM_FIELDS)

	def on_trash(self):
		if self.status not in ("Packing", "Cancelled") or self.delivery_note:
			frappe.throw(
				_("This packing has shipped: cancel its Delivery Note {0} instead.").format(
					self.delivery_note or ""
				)
			)
		if any((row.packed_qty or 0) > 0 for row in self.items):
			frappe.msgprint(_("The goods packed so far are still at the packing area."), alert=True)

	def tracking_links(self) -> list[dict]:
		from ware_flow.wms_outbound.doctype.wms_carrier.wms_carrier import tracking_link

		url = frappe.db.get_value("WMS Carrier", self.carrier, "tracking_url") if self.carrier else None
		return [
			{"carton_no": p.carton_no, "tracking_no": p.tracking_no, "url": tracking_link(url, p.tracking_no)}
			for p in self.packages
		]
