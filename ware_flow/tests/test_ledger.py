"""The location sub-ledger follows ERPNext: receipts land on the dock (or the location on the row) with putaway
tasks, issues come from the best locations, cancellations reverse from wherever the stock went, and a Stock
Reconciliation made in ERPNext is matched."""

import frappe

from ware_flow.tests import factories as f
from ware_flow.tests.base import WareFlowTestCase
from ware_flow.utils import putaway


class TestLedger(WareFlowTestCase):
	def setUp(self):
		super().setUp()
		self.item = f.item("_WF Box", size=(20, 20, 20))

	def tasks_for(self, se):
		return frappe.get_all(
			"WMS Putaway Task",
			filters={"voucher_type": "Stock Entry", "voucher_no": se.name},
			fields=["name", "qty", "suggested_location", "status"],
		)

	def test_receipt_lands_on_the_dock_with_a_putaway_task(self):
		se = f.receive(self.warehouse, self.item, 12)
		self.assertEqual(self.qty_at(self.wh.receiving_location, self.item), 12)
		tasks = self.tasks_for(se)
		self.assertEqual(sum(t.qty for t in tasks), 12)
		self.assertTrue(all(t.suggested_location for t in tasks))

	def test_putaway_moves_the_goods(self):
		se = f.receive(self.warehouse, self.item, 5)
		task = self.tasks_for(se)[0]
		putaway.complete(task.name, task.suggested_location)
		self.assertEqual(self.qty_at(self.wh.receiving_location, self.item), 5 - task.qty)
		self.assertEqual(self.qty_at(task.suggested_location, self.item), task.qty)
		done = frappe.get_doc("WMS Putaway Task", task.name)
		self.assertEqual((done.status, done.followed_suggestion), ("Done", 1))

	def test_other_location_needs_a_reason(self):
		se = f.receive(self.warehouse, self.item, 2)
		task = self.tasks_for(se)[0]
		other = f.loc("B", 4, 2) if task.suggested_location != f.loc("B", 4, 2) else f.loc("B", 3, 2)
		with self.assertRaises(frappe.ValidationError):
			putaway.complete(task.name, other)
		putaway.complete(task.name, other, override_reason="Closer Location")
		self.assertEqual(self.qty_at(other, self.item), task.qty)

	def test_receipt_to_a_chosen_location(self):
		se = f.receive(self.warehouse, self.item, 7, location=f.loc("A", 2, 2))
		self.assertEqual(self.qty_at(f.loc("A", 2, 2), self.item), 7)
		self.assertFalse(self.tasks_for(se))

	def test_cancelled_receipt_takes_the_stock_back_from_where_it_went(self):
		se = f.receive(self.warehouse, self.item, 3)
		task = self.tasks_for(se)[0]
		putaway.complete(task.name, task.suggested_location)
		se.reload()
		se.cancel()
		self.assertEqual(self.qty_at(task.suggested_location, self.item), 0)
		self.assertEqual(self.qty_at(self.wh.receiving_location, self.item), 0)
		self.assertEqual(f.erpnext_qty(self.warehouse, self.item), 0)

	def test_issue_takes_from_the_pick_face_first(self):
		f.receive(self.warehouse, self.item, 4, location=f.loc("A", 1, 1))
		f.receive(self.warehouse, self.item, 20, location=f.loc("A", 3, 2))
		f.issue(self.warehouse, self.item, 3)
		self.assertEqual(self.qty_at(f.loc("A", 1, 1), self.item), 1)
		self.assertEqual(self.qty_at(f.loc("A", 3, 2), self.item), 20)

	def test_issue_from_a_chosen_location(self):
		f.receive(self.warehouse, self.item, 4, location=f.loc("A", 1, 1))
		f.receive(self.warehouse, self.item, 6, location=f.loc("A", 3, 2))
		f.issue(self.warehouse, self.item, 5, location=f.loc("A", 3, 2))
		self.assertEqual(self.qty_at(f.loc("A", 3, 2), self.item), 1)
		self.assertEqual(self.qty_at(f.loc("A", 1, 1), self.item), 4)

	def test_location_of_another_warehouse_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			f.receive(self.warehouse, self.item, 1, location="NOT-A-LOCATION", submit=False)

	def test_erpnext_stock_reconciliation_is_matched(self):
		f.receive(self.warehouse, self.item, 10, location=f.loc("A", 2, 2))
		company = frappe.get_cached_value("Warehouse", self.warehouse, "company")
		sr = frappe.get_doc(
			{
				"doctype": "Stock Reconciliation",
				"company": company,
				"purpose": "Stock Reconciliation",
				"expense_account": frappe.get_cached_value("Company", company, "stock_adjustment_account"),
				"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
				"items": [
					{"item_code": self.item, "warehouse": self.warehouse, "qty": 13, "valuation_rate": 10}
				],
			}
		)
		sr.insert()
		sr.submit()
		self.assertEqual(self.qty_at(self.wh.default_location, self.item), 3)
		self.assertEqual(self.qty_at(f.loc("A", 2, 2), self.item), 10)

	def test_ledger_rows_are_written(self):
		f.receive(self.warehouse, self.item, 2, location=f.loc("A", 2, 2))
		rows = frappe.get_all(
			"WMS Stock Ledger",
			filters={"item_code": self.item},
			fields=["movement", "qty_change", "qty_after"],
		)
		self.assertEqual([(r.movement, r.qty_change, r.qty_after) for r in rows], [("Receipt", 2, 2)])
