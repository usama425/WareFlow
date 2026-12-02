"""Cycle counts: frozen locations, blind counting, a recount for lines outside the tolerance, posting through an
ERPNext Stock Reconciliation that adjusts each location, and undoing it when the reconciliation is cancelled."""

import frappe

from ware_flow.tests import factories as f
from ware_flow.tests.base import WareFlowTestCase
from ware_flow.utils import counting


class TestCounting(WareFlowTestCase):
	def setUp(self):
		super().setUp()
		self.item = f.item("_WF Bolts")
		self.location = f.loc("A", 2, 2)
		f.receive(self.warehouse, self.item, 10, location=self.location)

	def count(self):
		name = counting.create(self.warehouse, "Locations", locations=[self.location])
		counting.start(name)
		return name

	def test_start_freezes_the_locations(self):
		name = self.count()
		self.assertEqual(frappe.db.get_value("WMS Location", self.location, "status"), "Counting")
		counting.cancel(name)
		self.assertEqual(frappe.db.get_value("WMS Location", self.location, "status"), "Active")

	def test_a_count_that_matches_posts_without_a_reconciliation(self):
		name = self.count()
		counting.record(name, self.location, [{"item_code": self.item, "qty": 10}])
		self.assertEqual(counting.complete(name), "Posted")
		doc = frappe.get_doc("WMS Cycle Count", name)
		self.assertFalse(doc.stock_reconciliation)
		self.assertEqual(doc.accuracy, 100)
		self.assertEqual(frappe.db.get_value("WMS Location", self.location, "status"), "Active")

	def test_difference_is_recounted_then_posted_to_erpnext(self):
		name = self.count()
		counting.record(name, self.location, [{"item_code": self.item, "qty": 7}])
		self.assertEqual(counting.complete(name), "Recount")
		counting.record(name, self.location, [{"item_code": self.item, "qty": 8}])
		self.assertEqual(counting.complete(name), "Pending Approval")
		counting.post(name)
		doc = frappe.get_doc("WMS Cycle Count", name)
		self.assertEqual(doc.status, "Posted")
		self.assertTrue(doc.stock_reconciliation)
		line = doc.lines[0]
		self.assertEqual((line.counted_qty, line.recount_qty, line.recounted, line.variance), (7, 8, 1, -2))
		self.assertEqual(self.qty_at(self.location, self.item), 8)
		self.assertEqual(f.erpnext_qty(self.warehouse, self.item), 8)

		frappe.get_doc("Stock Reconciliation", doc.stock_reconciliation).cancel()
		self.assertEqual(self.qty_at(self.location, self.item), 10)
		self.assertEqual(frappe.db.get_value("WMS Cycle Count", name, "status"), "Pending Approval")

	def test_items_found_where_they_were_not_expected(self):
		other = f.item("_WF Nuts")
		name = self.count()
		counting.record(
			name, self.location, [{"item_code": self.item, "qty": 10}, {"item_code": other, "qty": 3}]
		)
		doc = frappe.get_doc("WMS Cycle Count", name)
		found = [line for line in doc.lines if line.item_code == other]
		self.assertEqual((len(found), found[0].found_in_count, found[0].system_qty), (1, 1, 0))

	def test_frozen_locations_are_not_picked(self):
		self.count()
		order = f.sales_order(self.warehouse, [(self.item, 2)])
		from ware_flow.utils import picking

		wave = picking.create_wave(self.warehouse, [order])
		with self.assertRaises(frappe.ValidationError):
			picking.release(wave)
