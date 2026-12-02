# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from ware_flow.utils.guard import keep_system_values

SYSTEM_FIELDS = (
	"status",
	"route_method",
	"route_distance",
	"unoptimised_distance",
	"distance_saved",
	"estimated_minutes",
	"route_json",
	"progress",
	"total_lines",
	"picked_lines",
	"short_lines",
	"total_qty",
	"picked_qty",
	"released_on",
	"released_by",
	"picked_on",
	"completed_on",
	"warehouse",
	"pack_station",
)


class WMSPickWave(Document):
	def validate(self):
		before = self.get_doc_before_save()
		if before and before.status != "Draft":
			keep_system_values(self, ("orders", "lines"), SYSTEM_FIELDS)
			return
		if self.status == "Draft":
			self.validate_orders()
		if (
			self.pack_station
			and frappe.db.get_value("WMS Pack Station", self.pack_station, "warehouse") != self.warehouse
		):
			frappe.throw(_("Pack station {0} is in another warehouse.").format(self.pack_station))

	def validate_orders(self):
		from ware_flow.utils.erpnext import pending_order_lines
		from ware_flow.utils.picking import orders_in_open_waves

		seen = set()
		busy = orders_in_open_waves()
		for row in self.orders:
			if row.sales_order in seen:
				frappe.throw(_("Row {0}: {1} is listed twice.").format(row.idx, row.sales_order))
			seen.add(row.sales_order)
			so = frappe.db.get_value(
				"Sales Order",
				row.sales_order,
				["docstatus", "customer", "customer_name", "delivery_date", "wms_wave"],
				as_dict=True,
			)
			if not so or so.docstatus != 1:
				frappe.throw(_("Row {0}: Sales Order {1} is not submitted.").format(row.idx, row.sales_order))
			if row.sales_order in busy and so.wms_wave != self.name:
				frappe.throw(
					_("Row {0}: {1} is already in wave {2}.").format(row.idx, row.sales_order, so.wms_wave)
				)
			lines = pending_order_lines(row.sales_order, self.warehouse)
			if not lines:
				frappe.throw(
					_("Row {0}: nothing is left to ship from {1} on {2}.").format(
						row.idx, self.warehouse, row.sales_order
					)
				)
			row.update(
				{
					"customer": so.customer,
					"customer_name": so.customer_name,
					"delivery_date": so.delivery_date,
					"line_count": len(lines),
					"qty": sum(flt(r.pending) for r in lines),
					"status": row.status or "Pending",
				}
			)

	def on_update(self):
		if self.status != "Draft":
			return
		for row in self.orders:
			frappe.db.set_value(
				"Sales Order",
				row.sales_order,
				{"wms_wave": self.name, "wms_status": "In Wave"},
				update_modified=False,
			)
		before = self.get_doc_before_save()
		if before:
			removed = {r.sales_order for r in before.orders} - {r.sales_order for r in self.orders}
			for name in removed:
				if frappe.db.get_value("Sales Order", name, "wms_wave") == self.name:
					frappe.db.set_value(
						"Sales Order", name, {"wms_wave": None, "wms_status": None}, update_modified=False
					)

	def on_trash(self):
		if self.status not in ("Draft", "Cancelled"):
			frappe.throw(_("Cancel the wave first: it has reserved stock."))
		for row in self.orders:
			if frappe.db.get_value("Sales Order", row.sales_order, "wms_wave") == self.name:
				frappe.db.set_value(
					"Sales Order",
					row.sales_order,
					{"wms_wave": None, "wms_status": None},
					update_modified=False,
				)
