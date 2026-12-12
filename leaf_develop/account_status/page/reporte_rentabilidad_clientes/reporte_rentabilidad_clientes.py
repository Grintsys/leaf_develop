# -*- coding: utf-8 -*-
from __future__ import unicode_literals

from io import BytesIO
import hashlib
import json
import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, today
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _check_permissions():
    """Verify the current user can read Sales Invoice and Customer records."""
    if not frappe.has_permission("Sales Invoice", "read"):
        frappe.throw(
            _("No tiene permisos para consultar Facturas de Venta"),
            frappe.PermissionError,
        )
    if not frappe.has_permission("Customer", "read"):
        frappe.throw(
            _("No tiene permisos para consultar Clientes"),
            frappe.PermissionError,
        )


@frappe.whitelist()
def get_default_company():
    """Return user's default company or the first permitted company."""
    _check_permissions()
    default_company = (
        frappe.defaults.get_user_default("Company")
        or frappe.db.get_single_value("Global Defaults", "default_company")
    )
    if default_company and frappe.db.exists("Company", default_company):
        currency = frappe.db.get_value("Company", default_company, "default_currency") or "HNL"
        return {"company": default_company, "currency": currency}

    companies = frappe.get_list("Company", fields=["name", "default_currency"], limit_page_length=1)
    if companies:
        return {
            "company": companies[0]["name"],
            "currency": companies[0].get("default_currency") or "HNL",
        }
    return {"company": None, "currency": "HNL"}


def _parse_naming_series(naming_series):
    """Normalize naming_series filter input into a clean list of non-empty strings."""
    if not naming_series:
        return []
    if isinstance(naming_series, (list, tuple)):
        return [str(s).strip() for s in naming_series if str(s).strip()]
    if isinstance(naming_series, str):
        raw = naming_series.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(s).strip() for s in parsed if str(s).strip()]
        except Exception:
            pass
        return [s.strip() for s in raw.split(",") if s.strip()]
    return []


@frappe.whitelist()
def get_naming_series_options(company=None):
    """Return available Sales Invoice naming series (used in DB + configured in DocType)."""
    _check_permissions()

    where_clauses = [
        "docstatus = 1",
        "naming_series IS NOT NULL",
        "naming_series != ''",
    ]
    params = {}
    if company:
        where_clauses.append("company = %(company)s")
        params["company"] = company

    db_rows = frappe.db.sql(
        """
        SELECT naming_series, COUNT(*) AS invoice_count
        FROM `tabSales Invoice`
        WHERE {where_sql}
        GROUP BY naming_series
        ORDER BY invoice_count DESC, naming_series ASC
        """.format(where_sql=" AND ".join(where_clauses)),
        params,
        as_dict=True,
    )

    seen = {}
    options = []
    for row in db_rows:
        series = (row.get("naming_series") or "").strip()
        if series and series not in seen:
            seen[series] = True
            count = cint(row.get("invoice_count"))
            options.append({
                "value": series,
                "description": _("{0} facturas").format(count),
            })

    meta_field = frappe.get_meta("Sales Invoice").get_field("naming_series")
    meta_options = (meta_field.options or "").splitlines() if meta_field else []
    for opt in meta_options:
        series = opt.strip()
        if series and series not in seen:
            seen[series] = True
            options.append({
                "value": series,
                "description": _("Serie configurada"),
            })

    return options


def _build_invoice_where(
    company=None,
    from_date=None,
    to_date=None,
    customer_group=None,
    territory=None,
    customer=None,
    naming_series=None,
):
    """Build parameterized SQL WHERE clauses for submitted Sales Invoices."""
    clauses = ["si.docstatus = 1"]
    params = {}
    needs_customer_join = False

    if company:
        clauses.append("si.company = %(company)s")
        params["company"] = company
    if from_date:
        clauses.append("si.posting_date >= %(from_date)s")
        params["from_date"] = str(getdate(from_date))
    if to_date:
        clauses.append("si.posting_date <= %(to_date)s")
        params["to_date"] = str(getdate(to_date))
    if customer_group:
        clauses.append("COALESCE(NULLIF(c.customer_group, ''), si.customer_group) = %(customer_group)s")
        params["customer_group"] = customer_group
        needs_customer_join = True
    if territory:
        clauses.append("COALESCE(NULLIF(c.territory, ''), si.territory) = %(territory)s")
        params["territory"] = territory
        needs_customer_join = True
    if customer:
        clauses.append("si.customer = %(customer)s")
        params["customer"] = customer

    series_list = _parse_naming_series(naming_series)
    if series_list:
        clauses.append("si.naming_series IN %(naming_series)s")
        params["naming_series"] = tuple(series_list)

    return " AND ".join(clauses), params, needs_customer_join


def _get_customer_documents_summary(company=None, customer=None):
    """Fetch unpaid/overdue migrated balances from custom DocType `Customer Documents`."""
    if not frappe.db.table_exists("Customer Documents"):
        return {}

    clauses = ["cd.docstatus = 1", "IFNULL(cd.outstanding_amount, 0) > 0.01"]
    params = {}
    if company:
        clauses.append("cd.company = %(company)s")
        params["company"] = company
    if customer:
        clauses.append("cd.customer = %(customer)s")
        params["customer"] = customer

    rows = frappe.db.sql(
        """
        SELECT
            cd.customer,
            COUNT(*) AS cd_open_count,
            COALESCE(SUM(cd.outstanding_amount), 0) AS cd_outstanding,
            SUM(
                CASE
                    WHEN cd.due_date IS NOT NULL AND cd.due_date < CURDATE()
                    THEN 1 ELSE 0
                END
            ) AS cd_overdue_count,
            COALESCE(SUM(
                CASE
                    WHEN cd.due_date IS NOT NULL AND cd.due_date < CURDATE()
                    THEN cd.outstanding_amount ELSE 0
                END
            ), 0) AS cd_overdue_amount
        FROM `tabCustomer Documents` cd
        WHERE {where_sql}
        GROUP BY cd.customer
        """.format(where_sql=" AND ".join(clauses)),
        params,
        as_dict=True,
    )
    return {r["customer"]: r for r in rows}


def _populate_top_items_for_customers(rows, where_sql, params, customer_join_sql):
    """Fetch top purchased item ONLY for the final shortlisted Top-N customers (major perf boost)."""
    customers = list({r["customer"] for r in rows if r.get("customer")})
    if not customers:
        return

    q_params = dict(params)
    q_params["top_customers"] = tuple(customers)

    top_item_rows = frappe.db.sql(
        """
        SELECT
            si.customer,
            sii.item_code,
            COALESCE(NULLIF(sii.item_name, ''), sii.item_code) AS item_name,
            COALESCE(SUM(sii.qty), 0) AS item_qty
        FROM `tabSales Invoice` si
        {customer_join_sql}
        INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        WHERE {where_sql}
          AND si.customer IN %(top_customers)s
        GROUP BY si.customer, sii.item_code, item_name
        ORDER BY si.customer, item_qty DESC
        """.format(where_sql=where_sql, customer_join_sql=customer_join_sql),
        q_params,
        as_dict=True,
    )
    top_by_cust = {}
    for r in top_item_rows:
        if r["customer"] not in top_by_cust:
            top_by_cust[r["customer"]] = {
                "item_code": r["item_code"],
                "item_name": r["item_name"],
                "item_qty": flt(r["item_qty"], 2),
            }

    for row in rows:
        info = top_by_cust.get(row["customer"]) or {}
        row["top_item_code"] = info.get("item_code") or ""
        row["top_item_name"] = info.get("item_name") or "-"
        row["top_item_qty"] = flt(info.get("item_qty"), 2)


def _normalize_weights(w_billed=40, w_paid=30, w_ontime_speed=20, w_overdue=10):
    """Parse and normalize the 4 ranking criteria weights so they sum to 100."""
    raw = {
        "billed": max(flt(w_billed), 0.0),
        "paid": max(flt(w_paid), 0.0),
        "ontime_speed": max(flt(w_ontime_speed), 0.0),
        "overdue": max(flt(w_overdue), 0.0),
    }
    total = sum(raw.values())
    if total <= 0:
        return {"billed": 40.0, "paid": 30.0, "ontime_speed": 20.0, "overdue": 10.0}
    return {k: round((v / total) * 100.0, 2) for k, v in raw.items()}


def _compute_customer_rows(where_sql, params, weights=None, company=None, customer=None, needs_customer_join=False):
    """Aggregate sales, payments, items, Customer Documents debt, and punctuality per customer."""
    if not weights:
        weights = _normalize_weights()
    customer_join_sql = "LEFT JOIN `tabCustomer` c ON c.name = si.customer" if needs_customer_join else ""
    sales_rows = frappe.db.sql(
        """
        SELECT
            si.customer,
            COALESCE(NULLIF(c.customer_name, ''), NULLIF(si.customer_name, ''), si.customer) AS customer_name,
            COALESCE(NULLIF(c.customer_group, ''), NULLIF(si.customer_group, ''), 'Sin Grupo') AS customer_group,
            COALESCE(NULLIF(c.territory, ''), NULLIF(si.territory, ''), 'Sin Territorio') AS territory,
            SUM(CASE WHEN IFNULL(si.is_return, 0) = 0 THEN 1 ELSE 0 END) AS invoice_count,
            SUM(CASE WHEN IFNULL(si.is_return, 0) = 1 THEN 1 ELSE 0 END) AS return_count,
            COALESCE(SUM(si.base_grand_total), 0) AS total_billed,
            COALESCE(SUM(si.base_net_total), 0) AS net_billed,
            COALESCE(SUM(si.outstanding_amount), 0) AS outstanding_amount,
            SUM(
                CASE
                    WHEN IFNULL(si.is_return, 0) = 0
                     AND si.outstanding_amount > 0.01
                     AND si.due_date IS NOT NULL
                     AND si.due_date < CURDATE()
                    THEN 1 ELSE 0
                END
            ) AS overdue_invoices,
            COALESCE(SUM(
                CASE
                    WHEN IFNULL(si.is_return, 0) = 0
                     AND si.outstanding_amount > 0.01
                     AND si.due_date IS NOT NULL
                     AND si.due_date < CURDATE()
                    THEN si.outstanding_amount ELSE 0
                END
            ), 0) AS overdue_amount,
            MAX(si.posting_date) AS last_invoice_date
        FROM `tabSales Invoice` si
        LEFT JOIN `tabCustomer` c ON c.name = si.customer
        WHERE {where_sql}
        GROUP BY si.customer, customer_name, customer_group, territory
        """.format(where_sql=where_sql),
        params,
        as_dict=True,
    )

    if not sales_rows:
        return []

    item_rows = frappe.db.sql(
        """
        SELECT
            si.customer,
            COALESCE(SUM(sii.qty), 0) AS total_qty,
            COUNT(DISTINCT sii.item_code) AS distinct_items
        FROM `tabSales Invoice` si
        {customer_join_sql}
        INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        WHERE {where_sql}
        GROUP BY si.customer
        """.format(where_sql=where_sql, customer_join_sql=customer_join_sql),
        params,
        as_dict=True,
    )
    items_by_customer = {r["customer"]: r for r in item_rows}

    cd_by_customer = _get_customer_documents_summary(company=company, customer=customer)

    # Payment punctuality: measure days from invoice posting_date to last Payment Entry posting_date.
    # Separates invoices paid on/before due_date (criterion 3) vs paid after due_date (criterion 4).
    pay_rows = frappe.db.sql(
        """
        SELECT
            inv.customer,
            COUNT(*) AS settled_invoices,
            AVG(inv.days_to_pay) AS avg_payment_days,
            SUM(CASE WHEN inv.paid_on_time = 1 THEN 1 ELSE 0 END) AS paid_on_time_count,
            SUM(CASE WHEN inv.paid_on_time = 0 THEN 1 ELSE 0 END) AS paid_late_count,
            AVG(CASE WHEN inv.paid_on_time = 1 THEN inv.days_to_pay ELSE NULL END) AS avg_ontime_payment_days
        FROM (
            SELECT
                si.name,
                si.customer,
                GREATEST(
                    DATEDIFF(
                        COALESCE(MAX(pe.posting_date), si.posting_date),
                        si.posting_date
                    ),
                    0
                ) AS days_to_pay,
                CASE
                    WHEN COALESCE(MAX(pe.posting_date), si.posting_date) <= COALESCE(si.due_date, si.posting_date)
                    THEN 1 ELSE 0
                END AS paid_on_time
            FROM `tabSales Invoice` si
            {customer_join_sql}
            LEFT JOIN `tabPayment Entry Reference` per
                ON per.reference_doctype = 'Sales Invoice'
               AND per.reference_name = si.name
            LEFT JOIN `tabPayment Entry` pe
                ON pe.name = per.parent
               AND pe.docstatus = 1
            WHERE {where_sql}
              AND IFNULL(si.is_return, 0) = 0
              AND (si.outstanding_amount <= 0.01 OR pe.name IS NOT NULL)
            GROUP BY si.name, si.customer, si.posting_date, si.due_date
        ) inv
        GROUP BY inv.customer
        """.format(where_sql=where_sql, customer_join_sql=customer_join_sql),
        params,
        as_dict=True,
    )
    pay_by_customer = {r["customer"]: r for r in pay_rows}

    total_period_sales = sum(max(flt(r["total_billed"]), 0.0) for r in sales_rows) or 1.0
    max_sales = max((max(flt(r["total_billed"]), 0.0) for r in sales_rows), default=1.0) or 1.0

    enriched = []
    for r in sales_rows:
        cust = r["customer"]
        invoice_count = cint(r["invoice_count"])
        total_billed = flt(r["total_billed"], 2)
        net_billed = flt(r["net_billed"], 2)
        si_outstanding = max(flt(r["outstanding_amount"], 2), 0.0)
        total_paid = max(flt(total_billed - si_outstanding, 2), 0.0)
        si_overdue_invoices = cint(r["overdue_invoices"])
        si_overdue_amount = max(flt(r["overdue_amount"], 2), 0.0)

        # Include legacy/migrated balances from Customer Documents
        cd_info = cd_by_customer.get(cust) or {}
        cd_open_count = cint(cd_info.get("cd_open_count"))
        cd_outstanding = max(flt(cd_info.get("cd_outstanding"), 2), 0.0)
        cd_overdue_count = cint(cd_info.get("cd_overdue_count"))
        cd_overdue_amount = max(flt(cd_info.get("cd_overdue_amount"), 2), 0.0)

        outstanding = round(si_outstanding + cd_outstanding, 2)
        overdue_invoices = si_overdue_invoices + cd_overdue_count
        overdue_amount = round(si_overdue_amount + cd_overdue_amount, 2)

        effective_debt_base = total_billed + cd_outstanding
        collection_rate = (
            min(round((total_paid / effective_debt_base) * 100.0, 1), 100.0)
            if effective_debt_base > 0
            else 0.0
        )
        avg_ticket = flt(total_billed / invoice_count, 2) if invoice_count > 0 else 0.0
        sales_share = round((max(total_billed, 0.0) / total_period_sales) * 100.0, 2)

        item_info = items_by_customer.get(cust, {})
        total_qty = flt(item_info.get("total_qty"), 2)
        distinct_items = cint(item_info.get("distinct_items"))
        upt = flt(total_qty / invoice_count, 2) if invoice_count > 0 else 0.0

        pay_info = pay_by_customer.get(cust)
        if pay_info and cint(pay_info.get("settled_invoices")) > 0:
            avg_payment_days = round(flt(pay_info.get("avg_payment_days")), 1)
            settled_invoices = cint(pay_info.get("settled_invoices"))
            paid_on_time_count = cint(pay_info.get("paid_on_time_count"))
            paid_late_count = cint(pay_info.get("paid_late_count"))
            avg_ontime_payment_days = (
                round(flt(pay_info.get("avg_ontime_payment_days")), 1)
                if pay_info.get("avg_ontime_payment_days") is not None
                else None
            )
            on_time_rate = round((paid_on_time_count / settled_invoices) * 100.0, 1)
        else:
            avg_payment_days = None
            settled_invoices = 0
            paid_on_time_count = 0
            paid_late_count = 0
            avg_ontime_payment_days = None
            on_time_rate = 0.0

        if overdue_amount > 0.01:
            payment_status = "Vencido"
        elif outstanding <= 0.01:
            payment_status = "Al Día"
        else:
            payment_status = "Corriente"

        # 4-Criteria Weighted Score (0-100) following configurable priority weights:
        # 1) Billed amount (money)
        raw_billed = (max(total_billed, 0.0) / max_sales) * 100.0
        pts_billed = round(raw_billed * (weights["billed"] / 100.0), 2)

        # 2) Paid ratio of billed amount + unpaid Customer Documents
        raw_paid = collection_rate
        pts_paid = round(raw_paid * (weights["paid"] / 100.0), 2)

        # 3) Payment speed while NOT overdue (invoices paid on/before due_date)
        if avg_ontime_payment_days is not None and paid_on_time_count > 0:
            raw_ontime_speed = max(0.0, 1.0 - (avg_ontime_payment_days / 60.0)) * 100.0
        else:
            raw_ontime_speed = 0.0
        pts_ontime_speed = round(raw_ontime_speed * (weights["ontime_speed"] / 100.0), 2)

        # 4) Penalty for invoices paid already overdue OR currently overdue (Sales Invoice + Customer Documents)
        if cd_overdue_amount > 0.01:
            pts_overdue = 0.0
        else:
            total_docs_denom = invoice_count + cd_open_count
            late_or_overdue_count = paid_late_count + overdue_invoices
            if total_docs_denom > 0:
                clean_ratio = max(0.0, 1.0 - (late_or_overdue_count / float(total_docs_denom)))
                raw_overdue = clean_ratio * 100.0
            else:
                raw_overdue = 0.0
            pts_overdue = round(raw_overdue * (weights["overdue"] / 100.0), 2)

        raw_composite = pts_billed + pts_paid + pts_ontime_speed + pts_overdue
        # Delinquency multiplier: customers with overdue migrated debt in Customer Documents cannot rank high
        if cd_overdue_amount > 0.01:
            composite_score = round(raw_composite * 0.65, 1)
        elif overdue_amount > 0.01:
            composite_score = round(raw_composite * 0.85, 1)
        else:
            composite_score = round(raw_composite, 1)

        enriched.append({
            "customer": cust,
            "customer_name": r["customer_name"],
            "customer_group": r["customer_group"],
            "territory": r["territory"],
            "invoice_count": invoice_count,
            "return_count": cint(r["return_count"]),
            "total_billed": total_billed,
            "net_billed": net_billed,
            "total_paid": total_paid,
            "si_outstanding": si_outstanding,
            "cd_outstanding": cd_outstanding,
            "cd_overdue_count": cd_overdue_count,
            "cd_overdue_amount": cd_overdue_amount,
            "outstanding_amount": outstanding,
            "collection_rate": collection_rate,
            "avg_ticket": avg_ticket,
            "sales_share": sales_share,
            "total_qty": total_qty,
            "distinct_items": distinct_items,
            "upt": upt,
            "top_item_code": "",
            "top_item_name": "-",
            "top_item_qty": 0.0,
            "settled_invoices": settled_invoices,
            "avg_payment_days": avg_payment_days,
            "avg_ontime_payment_days": avg_ontime_payment_days,
            "paid_on_time_count": paid_on_time_count,
            "paid_late_count": paid_late_count,
            "on_time_rate": on_time_rate,
            "overdue_invoices": overdue_invoices,
            "overdue_amount": overdue_amount,
            "payment_status": payment_status,
            "pts_billed": pts_billed,
            "pts_paid": pts_paid,
            "pts_ontime_speed": pts_ontime_speed,
            "pts_overdue": pts_overdue,
            "composite_score": composite_score,
            "last_invoice_date": str(r["last_invoice_date"]) if r["last_invoice_date"] else "",
        })

    return enriched


@frappe.whitelist()
def get_customer_profitability_dashboard(
    company=None,
    from_date=None,
    to_date=None,
    customer_group=None,
    territory=None,
    customer=None,
    naming_series=None,
    top_n=20,
    w_billed=40,
    w_paid=30,
    w_ontime_speed=20,
    w_overdue=10,
    force_refresh=0,
):
    """Return KPIs, highlights, charts, and Top-N customer rankings across all criteria."""
    _check_permissions()

    limit_n = max(1, min(cint(top_n) or 20, 100))
    weights = _normalize_weights(w_billed, w_paid, w_ontime_speed, w_overdue)
    series_list = _parse_naming_series(naming_series)

    cache_key_payload = json.dumps(
        {
            "company": company or "",
            "from_date": str(from_date) if from_date else "",
            "to_date": str(to_date) if to_date else "",
            "customer_group": customer_group or "",
            "territory": territory or "",
            "customer": customer or "",
            "naming_series": series_list,
            "top_n": limit_n,
            "weights": weights,
        },
        sort_keys=True,
    )
    cache_key = "leaf_cust_prof_v2:" + hashlib.md5(cache_key_payload.encode("utf-8")).hexdigest()
    if not cint(force_refresh):
        cached = frappe.cache().get_value(cache_key)
        if cached:
            return cached

    where_sql, params, needs_customer_join = _build_invoice_where(
        company=company,
        from_date=from_date,
        to_date=to_date,
        customer_group=customer_group,
        territory=territory,
        customer=customer,
        naming_series=series_list,
    )

    rows = _compute_customer_rows(
        where_sql,
        params,
        weights=weights,
        company=company,
        customer=customer,
        needs_customer_join=needs_customer_join,
    )

    currency = "HNL"
    if company and frappe.db.exists("Company", company):
        currency = frappe.db.get_value("Company", company, "default_currency") or "HNL"
    else:
        currency = get_default_company().get("currency") or "HNL"

    # 1. Best customers overall (sales + payments composite score)
    ranking_overall = sorted(
        rows,
        key=lambda x: (x["composite_score"], x["total_paid"], x["total_billed"]),
        reverse=True,
    )[:limit_n]

    # 2. Highest revenue (money)
    ranking_revenue = sorted(
        rows,
        key=lambda x: (x["total_billed"], x["invoice_count"]),
        reverse=True,
    )[:limit_n]
    cum_share = 0.0
    for row in ranking_revenue:
        cum_share = round(min(cum_share + row["sales_share"], 100.0), 2)
        row["cumulative_share"] = cum_share

    # 3. Highest volume in items
    ranking_items = sorted(
        rows,
        key=lambda x: (x["total_qty"], x["distinct_items"], x["total_billed"]),
        reverse=True,
    )[:limit_n]

    # 4. Most punctual / up-to-date payers (no overdue first, lowest avg payment days, highest collection rate)
    ranking_punctuality = sorted(
        rows,
        key=lambda x: (
            1 if x["overdue_amount"] > 0.01 else 0,
            0 if x["payment_status"] == "Al Día" else (1 if x["payment_status"] == "Corriente" else 2),
            x["avg_payment_days"] if x["avg_payment_days"] is not None else 9999.0,
            -x["collection_rate"],
            -x["total_paid"],
        ),
    )[:limit_n]

    # Populate top_item_name ONLY for shortlisted Top-N item ranking rows (avoids scanning full DB)
    customer_join_sql = "LEFT JOIN `tabCustomer` c ON c.name = si.customer" if needs_customer_join else ""
    _populate_top_items_for_customers(ranking_items, where_sql, params, customer_join_sql)

    total_billed = round(sum(r["total_billed"] for r in rows), 2)
    total_paid = round(sum(r["total_paid"] for r in rows), 2)
    total_outstanding = round(sum(r["outstanding_amount"] for r in rows), 2)
    total_overdue = round(sum(r["overdue_amount"] for r in rows), 2)
    total_units = round(sum(r["total_qty"] for r in rows), 2)
    total_invoices = sum(r["invoice_count"] for r in rows)
    collection_rate_global = (
        min(round((total_paid / total_billed) * 100.0, 1), 100.0) if total_billed > 0 else 0.0
    )
    customers_up_to_date = sum(1 for r in rows if r["payment_status"] == "Al Día")
    dso_values = [r["avg_payment_days"] for r in rows if r["avg_payment_days"] is not None]
    avg_dso_global = round(sum(dso_values) / len(dso_values), 1) if dso_values else 0.0

    def _chart_payload(items, value_key, max_bars=10):
        subset = items[:max_bars]
        return {
            "labels": [
                (r["customer_name"][:22] + "...") if len(r["customer_name"]) > 25 else r["customer_name"]
                for r in subset
            ],
            "values": [flt(r.get(value_key) or 0, 2) for r in subset],
        }

    result = {
        "currency": currency,
        "top_n": limit_n,
        "weights": weights,
        "filters": {
            "company": company or "",
            "from_date": str(from_date) if from_date else "",
            "to_date": str(to_date) if to_date else "",
            "customer_group": customer_group or "",
            "territory": territory or "",
            "customer": customer or "",
            "naming_series": series_list,
        },
        "kpis": {
            "active_customers": len(rows),
            "customers_up_to_date": customers_up_to_date,
            "total_invoices": total_invoices,
            "total_billed": total_billed,
            "total_paid": total_paid,
            "total_outstanding": total_outstanding,
            "total_overdue": total_overdue,
            "total_cd_overdue": round(sum(r["cd_overdue_amount"] for r in rows), 2),
            "collection_rate": collection_rate_global,
            "total_units": total_units,
            "avg_dso_days": avg_dso_global,
        },
        "highlights": {
            "best_overall": ranking_overall[0] if ranking_overall else None,
            "top_revenue": ranking_revenue[0] if ranking_revenue else None,
            "top_items": ranking_items[0] if ranking_items else None,
            "most_punctual": ranking_punctuality[0] if ranking_punctuality else None,
        },
        "rankings": {
            "overall": ranking_overall,
            "revenue": ranking_revenue,
            "items": ranking_items,
            "punctuality": ranking_punctuality,
            "weighted": ranking_overall,
        },
        "charts": {
            "revenue": _chart_payload(ranking_revenue, "total_billed", 10),
            "paid_vs_billed": {
                "labels": [
                    (r["customer_name"][:18] + "...") if len(r["customer_name"]) > 21 else r["customer_name"]
                    for r in ranking_overall[:10]
                ],
                "billed": [flt(r["total_billed"], 2) for r in ranking_overall[:10]],
                "paid": [flt(r["total_paid"], 2) for r in ranking_overall[:10]],
            },
            "weighted_breakdown": {
                "labels": [
                    (r["customer_name"][:18] + "...") if len(r["customer_name"]) > 21 else r["customer_name"]
                    for r in ranking_overall[:10]
                ],
                "pts_billed": [flt(r["pts_billed"], 2) for r in ranking_overall[:10]],
                "pts_paid": [flt(r["pts_paid"], 2) for r in ranking_overall[:10]],
                "pts_ontime_speed": [flt(r["pts_ontime_speed"], 2) for r in ranking_overall[:10]],
                "pts_overdue": [flt(r["pts_overdue"], 2) for r in ranking_overall[:10]],
            },
            "items": _chart_payload(ranking_items, "total_qty", 10),
            "punctuality": {
                "labels": [
                    (r["customer_name"][:22] + "...") if len(r["customer_name"]) > 25 else r["customer_name"]
                    for r in ranking_punctuality[:10]
                    if r["avg_payment_days"] is not None
                ],
                "values": [
                    flt(r["avg_payment_days"], 1)
                    for r in ranking_punctuality[:10]
                    if r["avg_payment_days"] is not None
                ],
            },
        },
    }
    frappe.cache().set_value(cache_key, result, expires_in_sec=120)
    return result


@frappe.whitelist()
def get_customer_detail(customer, company=None, from_date=None, to_date=None, naming_series=None):
    """Return recent invoices and top purchased items for a single customer drill-down."""
    _check_permissions()
    if not customer:
        frappe.throw(_("Debe especificar un Cliente"))

    where_sql, params, _ = _build_invoice_where(
        company=company,
        from_date=from_date,
        to_date=to_date,
        customer=customer,
        naming_series=naming_series,
    )

    invoices = frappe.db.sql(
        """
        SELECT
            si.name,
            si.posting_date,
            si.due_date,
            si.base_grand_total AS grand_total,
            si.outstanding_amount,
            si.status,
            si.is_return
        FROM `tabSales Invoice` si
        LEFT JOIN `tabCustomer` c ON c.name = si.customer
        WHERE {where_sql}
        ORDER BY si.posting_date DESC, si.creation DESC
        LIMIT 15
        """.format(where_sql=where_sql),
        params,
        as_dict=True,
    )

    top_items = frappe.db.sql(
        """
        SELECT
            sii.item_code,
            COALESCE(NULLIF(sii.item_name, ''), sii.item_code) AS item_name,
            COALESCE(SUM(sii.qty), 0) AS total_qty,
            COALESCE(SUM(sii.base_amount), 0) AS total_amount
        FROM `tabSales Invoice` si
        LEFT JOIN `tabCustomer` c ON c.name = si.customer
        INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        WHERE {where_sql}
        GROUP BY sii.item_code, item_name
        ORDER BY total_qty DESC
        LIMIT 10
        """.format(where_sql=where_sql),
        params,
        as_dict=True,
    )

    for inv in invoices:
        inv["posting_date"] = str(inv["posting_date"]) if inv["posting_date"] else ""
        inv["due_date"] = str(inv["due_date"]) if inv["due_date"] else ""

    customer_documents = []
    if frappe.db.table_exists("Customer Documents"):
        cd_clauses = [
            "docstatus = 1",
            "customer = %(customer)s",
            "IFNULL(outstanding_amount, 0) > 0.01",
        ]
        cd_params = {"customer": customer}
        if company:
            cd_clauses.append("company = %(company)s")
            cd_params["company"] = company
        customer_documents = frappe.db.sql(
            """
            SELECT name, posting_date, due_date, grand_total, outstanding_amount, status
            FROM `tabCustomer Documents`
            WHERE {where_sql}
            ORDER BY due_date ASC, posting_date ASC
            LIMIT 20
            """.format(where_sql=" AND ".join(cd_clauses)),
            cd_params,
            as_dict=True,
        )
        for doc in customer_documents:
            doc["posting_date"] = str(doc["posting_date"]) if doc["posting_date"] else ""
            doc["due_date"] = str(doc["due_date"]) if doc["due_date"] else ""

    return {
        "customer": customer,
        "customer_name": frappe.db.get_value("Customer", customer, "customer_name") or customer,
        "invoices": invoices,
        "customer_documents": customer_documents,
        "top_items": top_items,
    }


@frappe.whitelist()
def export_customer_profitability_xlsx(
    company=None,
    from_date=None,
    to_date=None,
    customer_group=None,
    territory=None,
    customer=None,
    naming_series=None,
    top_n=20,
    w_billed=40,
    w_paid=30,
    w_ontime_speed=20,
    w_overdue=10,
):
    """Export all 5 rankings (including Weighted Criteria) to a styled Excel (.xlsx) workbook."""
    _check_permissions()

    data = get_customer_profitability_dashboard(
        company=company,
        from_date=from_date,
        to_date=to_date,
        customer_group=customer_group,
        territory=territory,
        customer=customer,
        naming_series=naming_series,
        top_n=top_n,
        w_billed=w_billed,
        w_paid=w_paid,
        w_ontime_speed=w_ontime_speed,
        w_overdue=w_overdue,
    )

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)

    def _populate_sheet(ws, title, headers, rows_data):
        ws.title = title
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for row_vals in rows_data:
            ws.append(row_vals)
        for col_idx in range(1, len(headers) + 1):
            col_letter = get_column_letter(col_idx)
            max_len = max(
                len(str(ws.cell(row=r_i, column=col_idx).value or ""))
                for r_i in range(1, ws.max_row + 1)
            )
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 42)

    ws_overall = wb.active
    _populate_sheet(
        ws_overall,
        "Top General",
        [
            "#", "Cliente", "Nombre", "Grupo", "Score", "Facturas",
            "Facturado", "Pagado", "Saldo Pendiente", "% Cobranza",
            "Días Prom. Pago", "Estado Pago",
        ],
        [
            [
                idx, r["customer"], r["customer_name"], r["customer_group"],
                r["composite_score"], r["invoice_count"], r["total_billed"],
                r["total_paid"], r["outstanding_amount"], r["collection_rate"],
                r["avg_payment_days"] if r["avg_payment_days"] is not None else "N/A",
                r["payment_status"],
            ]
            for idx, r in enumerate(data["rankings"]["overall"], start=1)
        ],
    )

    _populate_sheet(
        wb.create_sheet(),
        "Top Dinero",
        [
            "#", "Cliente", "Nombre", "Facturas", "Total Facturado",
            "Neto", "Ticket Promedio", "Pagado", "Pendiente",
            "% Participación", "% Acumulado",
        ],
        [
            [
                idx, r["customer"], r["customer_name"], r["invoice_count"],
                r["total_billed"], r["net_billed"], r["avg_ticket"],
                r["total_paid"], r["outstanding_amount"], r["sales_share"],
                r.get("cumulative_share", 0),
            ]
            for idx, r in enumerate(data["rankings"]["revenue"], start=1)
        ],
    )

    _populate_sheet(
        wb.create_sheet(),
        "Top Items",
        [
            "#", "Cliente", "Nombre", "Unidades Compradas", "Ítems Distintos",
            "Facturas", "Ítems / Factura", "Producto Principal", "Cant. Principal",
            "Total Facturado",
        ],
        [
            [
                idx, r["customer"], r["customer_name"], r["total_qty"],
                r["distinct_items"], r["invoice_count"], r["upt"],
                r["top_item_name"], r["top_item_qty"], r["total_billed"],
            ]
            for idx, r in enumerate(data["rankings"]["items"], start=1)
        ],
    )

    _populate_sheet(
        wb.create_sheet(),
        "Puntualidad Pagos",
        [
            "#", "Cliente", "Nombre", "Estado", "Días Prom. Pago",
            "% A Tiempo", "Facturas Liquidadas", "Facturas Vencidas",
            "Monto Vencido", "Total Pagado", "Saldo Pendiente",
        ],
        [
            [
                idx, r["customer"], r["customer_name"], r["payment_status"],
                r["avg_payment_days"] if r["avg_payment_days"] is not None else "N/A",
                r["on_time_rate"], r["settled_invoices"], r["overdue_invoices"],
                r["overdue_amount"], r["total_paid"], r["outstanding_amount"],
            ]
            for idx, r in enumerate(data["rankings"]["punctuality"], start=1)
        ],
    )

    w = data["weights"]
    _populate_sheet(
        wb.create_sheet(),
        "Ranking Ponderado",
        [
            "#", "Cliente", "Nombre", "Score Total",
            "Facturado", "Pts Facturado ({0}%)".format(w["billed"]),
            "Cobrado", "% Cobranza", "Pts Pagado ({0}%)".format(w["paid"]),
            "Días Sin Vencer", "Pts Rapidez ({0}%)".format(w["ontime_speed"]),
            "Pagadas Vencidas", "Vencidas Abiertas", "Saldo Vencido Doc. Cliente",
            "Pts Sin Vencido ({0}%)".format(w["overdue"]),
            "Estado",
        ],
        [
            [
                idx, r["customer"], r["customer_name"], r["composite_score"],
                r["total_billed"], r["pts_billed"],
                r["total_paid"], r["collection_rate"], r["pts_paid"],
                r["avg_ontime_payment_days"] if r["avg_ontime_payment_days"] is not None else "N/A",
                r["pts_ontime_speed"],
                r["paid_late_count"], r["overdue_invoices"], r["cd_overdue_amount"],
                r["pts_overdue"],
                r["payment_status"],
            ]
            for idx, r in enumerate(data["rankings"]["weighted"], start=1)
        ],
    )

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = "reporte_rentabilidad_clientes_{0}.xlsx".format(today())
    frappe.local.response.filename = filename
    frappe.local.response.filecontent = output.getvalue()
    frappe.local.response.type = "binary"
