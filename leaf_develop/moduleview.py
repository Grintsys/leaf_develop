import frappe


REPORT_NAME = "Estado de Cuenta"
PROFITABILITY_PAGE_NAME = "reporte-rentabilidad-clientes"
PROFITABILITY_PAGE_LABEL = "Reporte Rentabilidad de Clientes"
SUMMARY_REPORT_NAME = "Accounts Receivable Summary"


def _insert_after_summary(data, entry):
	if any(
		item.get("name") == entry["name"]
		for section in data
		for item in section.get("items", [])
	):
		return data

	for section in data:
		items = section.get("items", [])
		for index, item in enumerate(items):
			if item.get("name") == SUMMARY_REPORT_NAME:
				items.insert(index + 1, entry)
				return data

	return data


def add_report_link(data):
	return _insert_after_summary(data, {
		"type": "report",
		"name": REPORT_NAME,
		"label": REPORT_NAME,
		"doctype": "GL Entry",
		"is_query_report": 1
	})


def add_profitability_page_link(data):
	return _insert_after_summary(data, {
		"type": "page",
		"name": PROFITABILITY_PAGE_NAME,
		"label": PROFITABILITY_PAGE_LABEL,
		"icon": "fa fa-bar-chart"
	})


@frappe.whitelist()
def get_accounts_module_data(module):
	from frappe.desk import moduleview

	response = moduleview.get(module)
	if frappe.scrub(module) != "accounts" or not isinstance(response, dict):
		return response

	sections = response.get("data") or []

	if frappe.db.exists("Report", REPORT_NAME):
		report = frappe.get_doc("Report", REPORT_NAME)
		if report.is_permitted() and frappe.has_permission(report.ref_doctype, "report"):
			sections = add_report_link(sections)

	if frappe.db.exists("Page", PROFITABILITY_PAGE_NAME):
		page = frappe.get_doc("Page", PROFITABILITY_PAGE_NAME)
		if page.is_permitted() and frappe.has_permission("Sales Invoice", "read"):
			sections = add_profitability_page_link(sections)

	response["data"] = sections
	return response
