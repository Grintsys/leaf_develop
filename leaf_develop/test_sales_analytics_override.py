# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import unittest
import frappe
from leaf_develop import query_report_overrides


class TestSalesAnalyticsOverride(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = (
			frappe.db.get_single_value("Global Defaults", "default_company")
			or frappe.get_all("Company", pluck="name", limit=1)[0]
		)

	def test_get_script_adds_all_option(self):
		res = query_report_overrides.get_script("Sales Analytics")
		self.assertIn("script", res)
		self.assertIn('"value": "All"', res["script"])
		self.assertIn("Todas (All)", res["script"])

	def test_run_sales_analytics_all_for_customer_and_item(self):
		for tree_type in ("Customer", "Item", "Customer Group"):
			filters = {
				"tree_type": tree_type,
				"doc_type": "Sales Invoice",
				"value_quantity": "All",
				"from_date": "2026-01-01",
				"to_date": "2026-12-31",
				"company": self.company,
				"range": "Monthly",
			}
			res = query_report_overrides.run("Sales Analytics", filters=filters)
			fieldnames = [c["fieldname"] for c in res["columns"]]
			self.assertIn("total_value", fieldnames)
			self.assertIn("total_qty", fieldnames)
			self.assertTrue(any(f.endswith("_value") and f != "total_value" for f in fieldnames))
			self.assertTrue(any(f.endswith("_qty") and f != "total_qty" for f in fieldnames))

	def test_run_sales_analytics_value_still_uses_native(self):
		filters = {
			"tree_type": "Customer",
			"doc_type": "Sales Invoice",
			"value_quantity": "Value",
			"from_date": "2026-01-01",
			"to_date": "2026-12-31",
			"company": self.company,
			"range": "Monthly",
		}
		res = query_report_overrides.run("Sales Analytics", filters=filters)
		fieldnames = [c["fieldname"] for c in res["columns"]]
		self.assertIn("total", fieldnames)
		self.assertNotIn("total_qty", fieldnames)
