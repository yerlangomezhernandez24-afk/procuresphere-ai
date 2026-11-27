"""Versioned, tenant-scoped context for an official accounts-payable match."""
from ..enterprise.core import one, rows


def linked_records(db, actor, invoice, order, document, match, policy):
    args = {"org": actor.org_id, "order": order["id"], "request": order["req_id"], "supplier": invoice["supplier_id"]}
    parties = one(db, """SELECT r.id AS request_id,r.status AS request_status,r.version AS request_version,
                    s.id AS supplier_id,s.trade_name AS supplier_name,s.state AS supplier_state,
                    s.version AS supplier_version
            FROM requisitions r JOIN suppliers s ON s.org_id=r.org_id
            WHERE r.org_id=:org AND r.id=:request AND s.id=:supplier""", **args)
    receipts = rows(db, """SELECT r.id,r.delivery_reference,r.received_at,l.position,l.accepted,l.rejected
            FROM goods_receipts r JOIN goods_receipt_lines l ON l.org_id=r.org_id AND l.receipt_id=r.id
            WHERE r.org_id=:org AND r.order_id=:order ORDER BY r.received_at,r.id,l.position""", **args)
    return {
        "related": dict(parties) if parties else {},
        "receipts": receipts,
        "document_id": document["id"] if document else None,
        "document_status": document["status"] if document else "ABSENT",
        "invoice_revision": invoice["content_version"],
        "order_total": str(order["total"]),
        "matching_policy_current": dict(policy),
        "matching_policy_applied": match["result"]["policy"] if match else None,
    }
