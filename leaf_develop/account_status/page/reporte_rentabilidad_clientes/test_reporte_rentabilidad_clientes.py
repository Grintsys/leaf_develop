# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import unittest
import frappe
from leaf_develop.account_status.page.reporte_rentabilidad_clientes import (
    reporte_rentabilidad_clientes as panel,
)
from leaf_develop.moduleview import get_accounts_module_data


class TestReporteRentabilidadClientes(unittest.TestCase):
    def tearDown(self):
        frappe.set_user("Administrator")

    def test_dashboard_returns_expected_structure(self):
        frappe.set_user("Administrator")
        result = panel.get_customer_profitability_dashboard(top_n=20)

        self.assertIn("kpis", result)
        self.assertIn("highlights", result)
        self.assertIn("rankings", result)
        self.assertIn("charts", result)
        self.assertEqual(result["top_n"], 20)

        for key in ("overall", "revenue", "items", "punctuality"):
            self.assertIn(key, result["rankings"])
            self.assertLessEqual(len(result["rankings"][key]), 20)

        # Verify revenue ranking is sorted descending by total_billed
        rev = result["rankings"]["revenue"]
        for idx in range(len(rev) - 1):
            self.assertGreaterEqual(rev[idx]["total_billed"], rev[idx + 1]["total_billed"])

        # Verify items ranking is sorted descending by total_qty
        items = result["rankings"]["items"]
        for idx in range(len(items) - 1):
            self.assertGreaterEqual(items[idx]["total_qty"], items[idx + 1]["total_qty"])

    def test_accounts_moduleview_includes_profitability_page(self):
        frappe.set_user("Administrator")
        response = get_accounts_module_data("Accounts")
        sections = response.get("data") or []
        found = any(
            item.get("name") == "reporte-rentabilidad-clientes"
            and item.get("label") == "Reporte Rentabilidad de Clientes"
            for sec in sections
            for item in sec.get("items", [])
        )
        self.assertTrue(found, "Reporte Rentabilidad de Clientes debe aparecer en Accounts Receivable")

    def test_guest_user_is_denied(self):
        frappe.set_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            panel.get_customer_profitability_dashboard()

    def test_xlsx_export_produces_valid_workbook(self):
        frappe.set_user("Administrator")
        panel.export_customer_profitability_xlsx(top_n=20)
        self.assertEqual(frappe.local.response.type, "binary")
        self.assertTrue(frappe.local.response.filename.endswith(".xlsx"))
        self.assertTrue(frappe.local.response.filecontent.startswith(b"PK\x03\x04"))

    def test_naming_series_multi_filter(self):
        frappe.set_user("Administrator")
        self.assertEqual(panel._parse_naming_series(None), [])
        self.assertEqual(panel._parse_naming_series(""), [])
        self.assertEqual(panel._parse_naming_series("[]"), [])
        self.assertEqual(panel._parse_naming_series('["SERIE-A", "SERIE-B"]'), ["SERIE-A", "SERIE-B"])
        self.assertEqual(panel._parse_naming_series("SERIE-A, SERIE-B"), ["SERIE-A", "SERIE-B"])

        options = panel.get_naming_series_options()
        self.assertIsInstance(options, list)

        # Empty naming_series includes all series
        all_res = panel.get_customer_profitability_dashboard(naming_series="", top_n=20)
        self.assertEqual(all_res["filters"]["naming_series"], [])

        # Non-existent multiple series filters out all invoices cleanly
        empty_res = panel.get_customer_profitability_dashboard(
            naming_series='["__NO_EXISTE_1__", "__NO_EXISTE_2__"]',
            top_n=20,
        )
        self.assertEqual(empty_res["kpis"]["active_customers"], 0)
        self.assertEqual(empty_res["filters"]["naming_series"], ["__NO_EXISTE_1__", "__NO_EXISTE_2__"])

    def test_weighted_criteria_and_fifth_excel_sheet(self):
        frappe.set_user("Administrator")
        norm = panel._normalize_weights(50, 25, 25, 0)
        self.assertEqual(norm["billed"], 50.0)
        self.assertEqual(norm["paid"], 25.0)
        self.assertEqual(norm["ontime_speed"], 25.0)
        self.assertEqual(norm["overdue"], 0.0)

        res = panel.get_customer_profitability_dashboard(
            top_n=20, w_billed=40, w_paid=30, w_ontime_speed=20, w_overdue=10
        )
        self.assertEqual(res["weights"]["billed"], 40.0)
        self.assertIn("weighted", res["rankings"])
        self.assertIn("weighted_breakdown", res["charts"])
        if res["rankings"]["weighted"]:
            row = res["rankings"]["weighted"][0]
            for field in ("pts_billed", "pts_paid", "pts_ontime_speed", "pts_overdue", "paid_late_count"):
                self.assertIn(field, row)

        panel.export_customer_profitability_xlsx(
            top_n=20, w_billed=40, w_paid=30, w_ontime_speed=20, w_overdue=10
        )
        from io import BytesIO
        import openpyxl
        wb = openpyxl.load_workbook(BytesIO(frappe.local.response.filecontent))
        self.assertIn("Ranking Ponderado", wb.sheetnames)
        self.assertEqual(len(wb.sheetnames), 5)

    def test_customer_documents_integration_and_cache(self):
        frappe.set_user("Administrator")
        res = panel.get_customer_profitability_dashboard(top_n=20, force_refresh=1)
        self.assertIn("total_cd_overdue", res["kpis"])
        if res["rankings"]["overall"]:
            row = res["rankings"]["overall"][0]
            for field in ("cd_outstanding", "cd_overdue_count", "cd_overdue_amount"):
                self.assertIn(field, row)
        # Second call without force_refresh should serve cleanly from Redis cache
        res_cached = panel.get_customer_profitability_dashboard(top_n=20, force_refresh=0)
        self.assertEqual(res_cached["kpis"]["total_billed"], res["kpis"]["total_billed"])



