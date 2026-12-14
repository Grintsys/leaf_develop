# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import frappe
from frappe import _, scrub
from frappe.utils import flt
from six import iteritems

from erpnext.selling.report.sales_analytics.sales_analytics import Analytics


SALES_ANALYTICS_REPORT_NAME = "Sales Analytics"


class SalesAnalyticsAll(Analytics):
	"""Extension of standard ERPNext v12 Sales Analytics supporting Value + Quantity simultaneously."""

	def __init__(self, filters=None):
		super(SalesAnalyticsAll, self).__init__(filters)
		self.currency = (
			frappe.db.get_value("Company", self.filters.company, "default_currency")
			if self.filters.get("company")
			else None
		) or frappe.defaults.get_global_default("currency") or "HNL"

	def get_columns(self):
		self.columns = [{
			"label": _(self.filters.tree_type + " ID"),
			"options": self.filters.tree_type if self.filters.tree_type != "Order Type" else "",
			"fieldname": "entity",
			"fieldtype": "Link" if self.filters.tree_type != "Order Type" else "Data",
			"width": 140 if self.filters.tree_type != "Order Type" else 200,
		}]
		if self.filters.tree_type in ["Customer", "Supplier", "Item"]:
			self.columns.append({
				"label": _(self.filters.tree_type + " Name"),
				"fieldname": "entity_name",
				"fieldtype": "Data",
				"width": 140,
			})

		if self.filters.tree_type == "Item":
			self.columns.append({
				"label": _("UOM"),
				"fieldname": "stock_uom",
				"fieldtype": "Link",
				"options": "UOM",
				"width": 100,
			})

		for end_date in self.periodic_daterange:
			period = self.get_period(end_date)
			period_key = scrub(period)
			self.columns.append({
				"label": "{0} ({1})".format(_(period), _("Value")),
				"fieldname": "{0}_value".format(period_key),
				"fieldtype": "Currency",
				"options": "currency",
				"width": 130,
			})
			self.columns.append({
				"label": "{0} ({1})".format(_(period), _("Qty")),
				"fieldname": "{0}_qty".format(period_key),
				"fieldtype": "Float",
				"width": 110,
			})

		self.columns.append({
			"label": "{0} ({1})".format(_("Total"), _("Value")),
			"fieldname": "total_value",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 130,
		})
		self.columns.append({
			"label": "{0} ({1})".format(_("Total"), _("Qty")),
			"fieldname": "total_qty",
			"fieldtype": "Float",
			"width": 110,
		})

	def get_sales_transactions_based_on_order_type(self):
		self.entries = frappe.db.sql(
			"""
			select s.order_type as entity,
				s.base_net_total as value_field,
				s.total_qty as qty_field,
				s.{date_field}
			from `tab{doctype}` s
			where s.docstatus = 1
			  and s.company = %s
			  and s.{date_field} between %s and %s
			  and ifnull(s.order_type, '') != ''
			order by s.order_type
			""".format(date_field=self.date_field, doctype=self.filters.doc_type),
			(self.filters.company, self.filters.from_date, self.filters.to_date),
			as_dict=1,
		)
		self.get_teams()

	def get_sales_transactions_based_on_customers_or_suppliers(self):
		if self.filters.tree_type == "Customer":
			entity = "customer as entity"
			entity_name = "customer_name as entity_name"
		else:
			entity = "supplier as entity"
			entity_name = "supplier_name as entity_name"

		self.entries = frappe.get_all(
			self.filters.doc_type,
			fields=[
				entity,
				entity_name,
				"base_net_total as value_field",
				"total_qty as qty_field",
				self.date_field,
			],
			filters={
				"docstatus": 1,
				"company": self.filters.company,
				self.date_field: ("between", [self.filters.from_date, self.filters.to_date]),
			},
		)

		self.entity_names = {}
		for d in self.entries:
			self.entity_names.setdefault(d.entity, d.entity_name)

	def get_sales_transactions_based_on_items(self):
		self.entries = frappe.db.sql(
			"""
			select i.item_code as entity,
				i.item_name as entity_name,
				i.stock_uom,
				i.base_amount as value_field,
				i.stock_qty as qty_field,
				s.{date_field}
			from `tab{doctype} Item` i, `tab{doctype}` s
			where s.name = i.parent
			  and i.docstatus = 1
			  and s.company = %s
			  and s.{date_field} between %s and %s
			""".format(date_field=self.date_field, doctype=self.filters.doc_type),
			(self.filters.company, self.filters.from_date, self.filters.to_date),
			as_dict=1,
		)

		self.entity_names = {}
		for d in self.entries:
			self.entity_names.setdefault(d.entity, d.entity_name)

	def get_sales_transactions_based_on_customer_or_territory_group(self):
		if self.filters.tree_type == "Customer Group":
			entity_field = "customer_group as entity"
		elif self.filters.tree_type == "Supplier Group":
			entity_field = "supplier as entity"
			self.get_supplier_parent_child_map()
		else:
			entity_field = "territory as entity"

		self.entries = frappe.get_all(
			self.filters.doc_type,
			fields=[
				entity_field,
				"base_net_total as value_field",
				"total_qty as qty_field",
				self.date_field,
			],
			filters={
				"docstatus": 1,
				"company": self.filters.company,
				self.date_field: ("between", [self.filters.from_date, self.filters.to_date]),
			},
		)
		self.get_groups()

	def get_sales_transactions_based_on_item_group(self):
		self.entries = frappe.db.sql(
			"""
			select i.item_group as entity,
				i.base_amount as value_field,
				i.qty as qty_field,
				s.{date_field}
			from `tab{doctype} Item` i, `tab{doctype}` s
			where s.name = i.parent
			  and i.docstatus = 1
			  and s.company = %s
			  and s.{date_field} between %s and %s
			""".format(date_field=self.date_field, doctype=self.filters.doc_type),
			(self.filters.company, self.filters.from_date, self.filters.to_date),
			as_dict=1,
		)
		self.get_groups()

	def get_periodic_data(self):
		self.entity_periodic_data = frappe._dict()
		self.entity_periodic_qty = frappe._dict()

		for d in self.entries:
			if self.filters.tree_type == "Supplier Group":
				d.entity = self.parent_child_map.get(d.entity)
			period = self.get_period(d.get(self.date_field))
			self.entity_periodic_data.setdefault(d.entity, frappe._dict()).setdefault(period, 0.0)
			self.entity_periodic_data[d.entity][period] += flt(d.value_field)

			self.entity_periodic_qty.setdefault(d.entity, frappe._dict()).setdefault(period, 0.0)
			self.entity_periodic_qty[d.entity][period] += flt(d.qty_field)

			if self.filters.tree_type == "Item":
				self.entity_periodic_data[d.entity]["stock_uom"] = d.stock_uom

	def get_rows(self):
		self.data = []
		self.get_periodic_data()

		for entity, period_data in iteritems(self.entity_periodic_data):
			qty_data = self.entity_periodic_qty.get(entity, {})
			row = {
				"entity": entity,
				"entity_name": self.entity_names.get(entity),
				"currency": self.currency,
			}
			total_value = 0.0
			total_qty = 0.0
			for end_date in self.periodic_daterange:
				period = self.get_period(end_date)
				period_key = scrub(period)
				amount = flt(period_data.get(period, 0.0))
				qty = flt(qty_data.get(period, 0.0))
				row["{0}_value".format(period_key)] = amount
				row["{0}_qty".format(period_key)] = qty
				total_value += amount
				total_qty += qty

			row["total_value"] = total_value
			row["total_qty"] = total_qty

			if self.filters.tree_type == "Item":
				row["stock_uom"] = period_data.get("stock_uom")

			self.data.append(row)

	def get_rows_by_group(self):
		self.get_periodic_data()
		out = []

		for d in reversed(self.group_entries):
			row = {
				"entity": d.name,
				"indent": self.depth_map.get(d.name),
				"currency": self.currency,
			}
			total_value = 0.0
			total_qty = 0.0
			for end_date in self.periodic_daterange:
				period = self.get_period(end_date)
				period_key = scrub(period)
				amount = flt(self.entity_periodic_data.get(d.name, {}).get(period, 0.0))
				qty = flt(self.entity_periodic_qty.get(d.name, {}).get(period, 0.0))
				row["{0}_value".format(period_key)] = amount
				row["{0}_qty".format(period_key)] = qty
				if d.parent and (self.filters.tree_type != "Order Type" or d.parent == "Order Types"):
					self.entity_periodic_data.setdefault(d.parent, frappe._dict()).setdefault(period, 0.0)
					self.entity_periodic_data[d.parent][period] += amount
					self.entity_periodic_qty.setdefault(d.parent, frappe._dict()).setdefault(period, 0.0)
					self.entity_periodic_qty[d.parent][period] += qty
				total_value += amount
				total_qty += qty

			row["total_value"] = total_value
			row["total_qty"] = total_qty
			out = [row] + out
		self.data = out

	def get_chart_data(self):
		labels = [
			d.get("label")
			for d in self.columns
			if (d.get("fieldname") or "").endswith("_value")
			and d.get("fieldname") != "total_value"
		]
		self.chart = {
			"data": {
				"labels": labels,
				"datasets": [],
			},
			"type": "line",
		}


def execute_sales_analytics_all(filters=None):
	return SalesAnalyticsAll(filters).run()


SALES_ANALYTICS_JS_PATCH = """
;(function() {
	var cfg = frappe.query_reports["Sales Analytics"];
	if (!cfg || !cfg.filters) {
		return;
	}
	var vq = cfg.filters.find(function(f) { return f.fieldname === "value_quantity"; });
	if (vq && Array.isArray(vq.options)) {
		var has_all = vq.options.some(function(opt) { return opt && opt.value === "All"; });
		if (!has_all) {
			vq.options.push({ "value": "All", "label": __("Todas (All)") });
		}
	}

	var orig_get_dt_opts = cfg.get_datatable_options;
	cfg.get_datatable_options = function(options) {
		var res = orig_get_dt_opts ? orig_get_dt_opts.call(this, options) : options;
		if (!res || !res.events || !res.events.onCheckRow) {
			return res;
		}
		var orig_on_check = res.events.onCheckRow;
		res.events.onCheckRow = function(data) {
			var vq_val = frappe.query_report.get_filter_value("value_quantity");
			if (vq_val !== "All") {
				return orig_on_check.call(this, data);
			}
			var row_name = data[2].content;
			var tree_type = frappe.query_report.get_filter_value("tree_type");
			var start_idx = tree_type === "Customer" ? 4 : (tree_type === "Item" ? 5 : 3);
			var end_idx = data.length - 2;
			var row_values = [];
			for (var idx = start_idx; idx < end_idx; idx += 2) {
				row_values.push(data[idx] ? data[idx].content : 0);
			}

			var raw_data = frappe.query_report.chart.data;
			var new_datasets = raw_data.datasets || [];
			var found = false;
			for (var i = 0; i < new_datasets.length; i++) {
				if (new_datasets[i].name === row_name) {
					found = true;
					new_datasets.splice(i, 1);
					break;
				}
			}
			if (!found) {
				new_datasets.push({ name: row_name, values: row_values });
			}
			var new_data = { labels: raw_data.labels, datasets: new_datasets };
			setTimeout(function() { frappe.query_report.chart.update(new_data); }, 300);
			frappe.query_report.raw_chart_data = new_data;
		};
		return res;
	};
})();
"""


def patch_sales_analytics_script(script_response):
	"""Append the 'All' (Todas) option & chart handler to the Sales Analytics JS script."""
	if isinstance(script_response, dict) and script_response.get("script"):
		script_response["script"] = script_response["script"] + "\n" + SALES_ANALYTICS_JS_PATCH
	return script_response
