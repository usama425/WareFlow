"""Waves: releasing reserves stock and plans a route, picks move the goods to the packing area, short picks
are looked for elsewhere and reported, and packing ships the order on an ERPNext Delivery Note."""

import frappe

from ware_flow.tests import factories as f
from ware_flow.tests.base import WareFlowTestCase
from ware_flow.utils import packing, picking


class TestPicking(WareFlowTestCase):
	def setUp(self):
		super().setUp()
		self.item = f.item("_WF Gloves", size=(10, 10, 5), weight=0.2)
		f.receive(self.warehouse, self.item, 6, location=f.loc("A", 1, 1))
		f.receive(self.warehouse, self.item, 30, location=f.loc("B", 4, 2))
		self.order = f.sales_order(self.warehouse, [(self.item, 10)])

	def release(self):
		wave = picking.create_wave(self.warehouse, [self.order])
		result = picking.release(wave)
		return frappe.get_doc("WMS Pick Wave", wave), result

	def reserved(self, location):
		return (
			frappe.db.get_value(
				"WMS Location Stock", {"location": location, "item_code": self.item}, "reserved_qty"
			)
			or 0
		)

	def test_release_reserves_stock_and_plans_a_route(self):
		wave, result = self.release()
		self.assertEqual(wave.status, "Released")
		self.assertEqual(sum(line.qty for line in wave.lines), 10)
		# the pick face is emptied first, the rest comes from reserve
		self.assertEqual(self.reserved(f.loc("A", 1, 1)), 6)
		self.assertEqual(self.reserved(f.loc("B", 4, 2)), 4)
		self.assertGreater(result["distance"], 0)
		self.assertEqual(frappe.db.get_value("Sales Order", self.order, "wms_status"), "Allocated")

	def test_an_order_can_be_in_one_open_wave_only(self):
		self.release()
		with self.assertRaises(frappe.ValidationError):
			picking.create_wave(self.warehouse, [self.order])

	def test_picks_move_the_goods_to_the_packing_area(self):
		wave, _result = self.release()
		for line in wave.lines:
			picking.confirm_pick(wave.name, line.name, line.qty, location=line.location)
		wave.reload()
		self.assertEqual(wave.status, "Picked")
		self.assertEqual(self.qty_at(self.wh.packing_location, self.item), 10)
		self.assertEqual(self.reserved(f.loc("B", 4, 2)), 0)

	def test_wrong_location_is_refused(self):
		wave, _result = self.release()
		line = wave.lines[0]
		with self.assertRaises(frappe.ValidationError):
			picking.confirm_pick(wave.name, line.name, line.qty, location=f.loc("B", 1, 1))

	def test_short_pick_is_found_elsewhere_and_reported(self):
		wave, _result = self.release()
		first = next(line for line in wave.lines if line.location == f.loc("A", 1, 1))
		picking.confirm_pick(wave.name, first.name, 4, short_reason="Not Enough")
		wave.reload()
		extra = [line for line in wave.lines if line.status == "Open" and line.location == f.loc("B", 4, 2)]
		self.assertEqual(
			sum(line.qty for line in extra), 6
		)  # 4 from the first allocation, 2 more for the short
		issue = frappe.get_all(
			"WMS Exception",
			filters={"reference_name": wave.name, "exception_type": "Short Pick"},
			fields=["name", "cycle_count"],
		)
		self.assertEqual(len(issue), 1)
		self.assertTrue(issue[0].cycle_count)

	def test_cancel_releases_the_reservations(self):
		wave, _result = self.release()
		picking.cancel(wave.name)
		self.assertEqual(self.reserved(f.loc("A", 1, 1)), 0)
		self.assertEqual(self.reserved(f.loc("B", 4, 2)), 0)
		self.assertFalse(frappe.db.get_value("Sales Order", self.order, "wms_wave"))

	def test_pack_and_ship(self):
		wave, _result = self.release()
		for line in wave.lines:
			picking.confirm_pick(wave.name, line.name, line.qty, location=line.location)
		name = packing.open_packing(self.order, wave.name)
		packing.pack_item(name, self.item, 4)
		packing.close_carton(name)
		packing.pack_item(name, self.item, 6)
		dn = packing.complete(name)
		doc = frappe.get_doc("WMS Packing", name)
		self.assertEqual((doc.status, doc.total_cartons, doc.packed_qty), ("Shipped", 2, 10))
		self.assertEqual(frappe.db.get_value("Delivery Note", dn, "docstatus"), 1)
		self.assertEqual(self.qty_at(self.wh.packing_location, self.item), 0)
		self.assertEqual(f.erpnext_qty(self.warehouse, self.item), 26)
		self.assertEqual(frappe.db.get_value("Sales Order", self.order, "wms_status"), "Shipped")
		self.assertEqual(frappe.db.get_value("WMS Pick Wave", wave.name, "status"), "Completed")

		frappe.get_doc("Delivery Note", dn).cancel()
		self.assertEqual(self.qty_at(self.wh.packing_location, self.item), 10)
		self.assertEqual(frappe.db.get_value("WMS Packing", name, "status"), "Packed")

	def test_cannot_pack_more_than_picked(self):
		wave, _result = self.release()
		line = wave.lines[0]
		picking.confirm_pick(wave.name, line.name, line.qty, location=line.location)
		name = packing.open_packing(self.order, wave.name)
		with self.assertRaises(frappe.ValidationError):
			packing.pack_item(name, self.item, line.qty + 1)

	def test_cancelled_sales_order_frees_its_stock(self):
		self.release()
		so = frappe.get_doc("Sales Order", self.order)
		so.cancel()
		self.assertEqual(self.reserved(f.loc("A", 1, 1)), 0)
