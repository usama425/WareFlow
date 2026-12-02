"""Setting a warehouse up: codes, standard locations, generated racking, the warehouse's own stock brought in,
and who sees which warehouse."""

import frappe

from ware_flow.tests import factories as f
from ware_flow.tests.base import WareFlowTestCase
from ware_flow.utils import layout, permissions


class TestSetup(WareFlowTestCase):
	def test_activation_creates_the_standard_locations(self):
		for field in ("receiving_location", "packing_location", "default_location", "quarantine_location"):
			self.assertTrue(self.wh.get(field), field)
		self.assertEqual(
			frappe.db.get_value("WMS Location", self.wh.receiving_location, "location_type"), "Receiving"
		)
		self.assertEqual(frappe.db.get_value("Warehouse", self.warehouse, "wms_enabled"), 1)

	def test_generated_locations(self):
		self.assertTrue(frappe.db.exists("WMS Location", f.loc("A", 1, 1)))
		self.assertEqual(frappe.db.get_value("WMS Location", f.loc("A", 1, 1), "location_type"), "Pick Face")
		self.assertEqual(frappe.db.get_value("WMS Location", f.loc("B", 4, 2), "location_type"), "Storage")
		again = layout.generate(self.warehouse, "A-B", 1, 4, 1, 2)
		self.assertEqual((again["created"], again["skipped"]), (0, 16))

	def test_aisle_ranges(self):
		self.assertEqual(layout.aisle_names("A-C"), ["A", "B", "C"])
		self.assertEqual(layout.aisle_names("A, C,F"), ["A", "C", "F"])
		self.assertEqual(layout.aisle_names("1-3"), ["01", "02", "03"])

	def test_location_code_and_position(self):
		doc = frappe.get_doc(
			{"doctype": "WMS Location", "warehouse": self.warehouse, "aisle": "c", "bay": 2, "level": 3}
		).insert()
		self.assertEqual(doc.name, f.loc("C", 2, 3))
		self.assertEqual((doc.x, doc.y), (6.0, 1.8))

	def test_location_with_stock_cannot_be_deleted(self):
		item = f.item("_WF Tape")
		f.receive(self.warehouse, item, 1, location=f.loc("A", 2, 2))
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("WMS Location", f.loc("A", 2, 2))

	def test_existing_stock_is_brought_in_on_activation(self):
		item = f.item("_WF Paint")
		other = f.warehouse(self.company, "_WareFlow Test Overflow")
		f.receive(other, item, 9)
		f.wms_warehouse(other, code="WFO")
		row = frappe.get_doc("WMS Warehouse", other)
		self.assertEqual(self.qty_at(row.default_location, item), 9)

	def test_operators_see_their_own_warehouses(self):
		email = "wf.operator@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Op",
					"send_welcome_email": 0,
					"roles": [{"role": "WMS Operator"}],
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "WMS Operator", "user": email, "warehouses": [{"warehouse": self.warehouse}]}
		).insert()
		permissions.request_cache("operator_warehouses").clear()
		self.assertTrue(permissions.can_access_warehouse(self.warehouse, email))
		self.assertFalse(permissions.can_access_warehouse("Some Other Warehouse", email))
		self.assertIn(frappe.db.escape(self.warehouse), permissions.location_query(email))
		self.assertEqual(permissions.location_query("Administrator"), "")
