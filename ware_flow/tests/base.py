"""Shared base class for WareFlow's integration tests: they need ERPNext set up (a company with its accounts,
as the setup wizard leaves it) and run inside a transaction that is rolled back after every test."""

import unittest

import frappe

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe 14 and 15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

from ware_flow.tests import factories


class WareFlowTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = factories.company()
		if not self.company:
			raise unittest.SkipTest(
				"WareFlow's integration tests need a company: run ERPNext's setup wizard first"
			)
		factories.setup()
		self.warehouse = factories.warehouse(self.company)
		self.wh = factories.wms_warehouse(self.warehouse)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		factories.reset_caches()

	def qty_at(self, location, item_code, batch_no=None):
		return factories.qty_at(location, item_code, batch_no)
