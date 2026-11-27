"""Tenant-bound cohort extraction under one PostgreSQL snapshot."""
from datetime import UTC, datetime, time, timedelta

from ..enterprise.core import fail, one, rows
from ..sourcing.common import public

ROW_LIMIT = 2500
EVENT_LIMIT = 20000
SCHEMA_VERSION = 1

SOURCES = {
    "requests": "requisitions",
    "rfqs": "rfqs",
    "invitations": "rfq_invitations",
    "quotes": "quote_revisions",
    "awards": "sourcing_awards",
    "orders": "purchase_orders + budget_commitments",
    "lines": "purchase_order_lines",
    "receipts": "goods_receipts + goods_receipt_lines",
    "invoices": "ap_invoices + ap_match_runs",
    "matches": "ap_match_runs",
    "exceptions": "ap_exceptions",
    "decisions": "ap_financial_decisions",
    "workflows": "automation_executions",
    "movements": "budget_movements",
    "budgets": "budgets",
    "documents": "ap_documents (metadatos seleccionados)",
    "events": "audit_events + goods_receipts + automation_activity",
}

PROJECTIONS = {
    "rfqs": """SELECT id,req_id,state,category,opened_at,deadline,version FROM rfqs
        WHERE org_id=:org AND req_id=ANY(CAST(:requests AS uuid[])) ORDER BY id""",
    "invitations": """SELECT i.rfq_id,i.supplier_id,s.trade_name AS supplier,q.category,q.state,q.opened_at,q.deadline
        FROM rfq_invitations i JOIN suppliers s ON s.org_id=i.org_id AND s.id=i.supplier_id
        JOIN rfqs q ON q.org_id=i.org_id AND q.id=i.rfq_id
        WHERE i.org_id=:org AND i.rfq_id=ANY(CAST(:rfqs AS uuid[]))
          AND (CAST(:supplier AS uuid) IS NULL OR i.supplier_id=:supplier) ORDER BY i.rfq_id,i.supplier_id""",
    "quotes": """SELECT id,rfq_id,supplier_id,state,submitted_at,revision FROM quote_revisions
        WHERE org_id=:org AND rfq_id=ANY(CAST(:rfqs AS uuid[])) AND submitted_at IS NOT NULL
          AND (CAST(:supplier AS uuid) IS NULL OR supplier_id=:supplier) ORDER BY id""",
    "awards": """SELECT id,rfq_id,supplier_id,state,created_at,confirmed_at FROM sourcing_awards
        WHERE org_id=:org AND rfq_id=ANY(CAST(:rfqs AS uuid[]))
          AND (CAST(:supplier AS uuid) IS NULL OR supplier_id=:supplier) ORDER BY id""",
    "orders": """SELECT o.id,o.req_id,o.rfq_id,o.supplier_id,s.trade_name AS supplier,o.number,o.issued_at,
           o.expected_on,o.state,o.version,o.currency,o.total,o.budget_id,r.department_id,d.name AS department,
           f.category,c.held
        FROM purchase_orders o JOIN suppliers s ON s.org_id=o.org_id AND s.id=o.supplier_id
        JOIN requisitions r ON r.org_id=o.org_id AND r.id=o.req_id
        JOIN departments d ON d.org_id=r.org_id AND d.id=r.department_id
        JOIN rfqs f ON f.org_id=o.org_id AND f.id=o.rfq_id
        LEFT JOIN budget_commitments c ON c.org_id=o.org_id AND c.order_id=o.id
        WHERE o.org_id=:org AND o.req_id=ANY(CAST(:requests AS uuid[]))
          AND (CAST(:supplier AS uuid) IS NULL OR o.supplier_id=:supplier) ORDER BY o.id""",
    "lines": """SELECT order_id,position,description,unit,quantity,accepted,rejected,cancelled,total,
           pricing->>'unit_cost' AS unit_cost FROM purchase_order_lines
        WHERE org_id=:org AND order_id=ANY(CAST(:orders AS uuid[])) ORDER BY order_id,position""",
    "receipts": """SELECT r.id,r.order_id,r.received_at,r.delivery_reference,bool_or(l.rejected>0) AS has_rejection
        FROM goods_receipts r LEFT JOIN goods_receipt_lines l ON l.org_id=r.org_id AND l.receipt_id=r.id
        WHERE r.org_id=:org AND r.order_id=ANY(CAST(:orders AS uuid[]))
        GROUP BY r.org_id,r.id ORDER BY r.id""",
    "invoices": """SELECT i.id,i.order_id,i.document_id,i.invoice_number,i.currency,i.status,i.total,i.created_at,
           i.version,i.current_run_id,i.content_version,m.status AS match_status
        FROM ap_invoices i LEFT JOIN ap_match_runs m ON m.org_id=i.org_id AND m.id=i.current_run_id
                         AND m.invoice_revision=i.content_version
        WHERE i.org_id=:org AND i.order_id=ANY(CAST(:orders AS uuid[])) ORDER BY i.id""",
    "matches": """SELECT id,invoice_id,status,policy_version,invoice_revision,created_at FROM ap_match_runs
        WHERE org_id=:org AND invoice_id=ANY(CAST(:invoices AS uuid[])) ORDER BY created_at,id""",
    "exceptions": """SELECT id,invoice_id,code,state,created_at,updated_at,version FROM ap_exceptions
        WHERE org_id=:org AND invoice_id=ANY(CAST(:invoices AS uuid[])) ORDER BY id""",
    "decisions": """SELECT id,invoice_id,match_id,decision,created_at FROM ap_financial_decisions
        WHERE org_id=:org AND invoice_id=ANY(CAST(:invoices AS uuid[])) ORDER BY created_at,id""",
    "workflows": """SELECT id,invoice_id,workflow_id,revision,state,created_at,finished_at FROM automation_executions
        WHERE org_id=:org AND invoice_id=ANY(CAST(:invoices AS uuid[])) ORDER BY id""",
    "movements": """SELECT id,order_id,budget_id,kind,reserved_delta,committed_delta,occurred_at FROM budget_movements
        WHERE org_id=:org AND order_id=ANY(CAST(:orders AS uuid[])) ORDER BY id""",
    "documents": """SELECT id,kind,status,version,created_at FROM ap_documents
        WHERE org_id=:org AND id=ANY(CAST(:documents AS uuid[])) ORDER BY id""",
    "budgets": """SELECT b.id,b.currency,b.starts_on,b.ends_on,b.active,b.version,b.allocated,b.reserved-b.committed AS reserved,b.committed,
           b.allocated-b.reserved AS available,d.id AS department_id,d.name AS department
        FROM budgets b JOIN cost_centers c ON c.org_id=b.org_id AND c.id=b.cost_center_id
        JOIN departments d ON d.org_id=c.org_id AND d.id=c.department_id
        WHERE b.org_id=:org AND b.starts_on<=:end AND b.ends_on>=:start
          AND (CAST(:department AS uuid) IS NULL OR d.id=:department)
          AND (CAST(:currency AS text) IS NULL OR b.currency=:currency) ORDER BY b.id""",
    "suppliers": """SELECT id,trade_name AS supplier,state FROM suppliers WHERE org_id=:org ORDER BY id""",
}

REQUESTS = """SELECT r.id,r.number,r.department_id,d.name AS department,r.status,r.currency,r.created_at,r.version,
       f.category FROM requisitions r JOIN departments d ON d.org_id=r.org_id AND d.id=r.department_id
       LEFT JOIN rfqs f ON f.org_id=r.org_id AND f.req_id=r.id
       WHERE r.org_id=:org AND r.created_at>=:lower AND r.created_at<:upper
           AND (CAST(:department AS uuid) IS NULL OR r.department_id=:department)
           AND (CAST(:currency AS text) IS NULL OR r.currency=:currency)
           AND (CAST(:status AS text) IS NULL OR r.status=:status)
           AND (CAST(:category AS text) IS NULL OR f.category=:category)
           AND (CAST(:supplier AS uuid) IS NULL OR EXISTS (
               SELECT 1 FROM rfq_invitations i WHERE i.org_id=r.org_id AND i.rfq_id=f.id AND i.supplier_id=:supplier
           )) ORDER BY r.id"""


def bounded(db, sql, params, name, maximum=ROW_LIMIT):
    data = rows(db, sql + " LIMIT :row_limit", **params, row_limit=maximum + 1)
    if len(data) > maximum:
        fail(422, "analytics_population_limit", "Reducí el período o los filtros del snapshot.", source=name, limit=maximum)
    return data


def read(db, organization, filters):
    params = {"org": organization, **filters.model_dump(),
              "lower": datetime.combine(filters.start, time(), UTC),
              "upper": datetime.combine(filters.end + timedelta(days=1), time(), UTC)}
    captured = one(db, "SELECT transaction_timestamp() AS captured")["captured"]
    data = {"requests": bounded(db, REQUESTS, params, "requests")}
    params["requests"] = [row["id"] for row in data["requests"]]
    for name, sql in PROJECTIONS.items():
        data[name] = bounded(db, sql, params, name)
        if name in {"rfqs", "orders", "invoices"}:
            params[name] = [row["id"] for row in data[name]]
        if name == "invoices":
            params["documents"] = [row["document_id"] for row in data[name] if row["document_id"]]
    data["policies"] = rows(db, """SELECT DISTINCT ON (key) key,version,target_minutes,created_at
        FROM analytics_sla_policies WHERE org_id=:org ORDER BY key,version DESC""", org=organization)
    resources = {row["id"] for name in ("requests", "rfqs", "quotes", "awards", "orders",
                                        "invoices", "exceptions", "documents") for row in data[name]}
    audit_log = bounded(db, """SELECT id,resource,resource_id,action,occurred_at,previous_state,new_state,
         correlation_id,metadata->>'version' AS version,metadata->>'receipt_id' AS receipt_id,
         CASE WHEN supplier_actor_id IS NOT NULL THEN 'supplier' ELSE 'internal' END AS actor_role
         FROM audit_events WHERE org_id=:org AND resource_id=ANY(CAST(:resources AS uuid[]))
         ORDER BY occurred_at,id""", {"org": organization, "resources": sorted(resources)}, "audit_events", EVENT_LIMIT)
    worker_log = bounded(db, """SELECT id,execution_id,occurred_at,action,new_state,correlation_id,causation_id,
         CASE WHEN service IS NOT NULL THEN 'service' ELSE 'internal' END AS actor_role
         FROM automation_activity WHERE org_id=:org AND execution_id=ANY(CAST(:ids AS uuid[]))
         ORDER BY occurred_at,id""", {"org": organization, "ids": [row["id"] for row in data["workflows"]]},
         "automation_activity", EVENT_LIMIT)
    return captured, public(data), public(audit_log), public(worker_log)
