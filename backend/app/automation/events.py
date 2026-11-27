from uuid import UUID, uuid4

from ..enterprise.core import Actor, run

INVOICE_VALIDATED = "InvoiceValidated"
RECEIPT_RECORDED = "GoodsReceiptRecorded"


def emit(db, actor: Actor, kind: str, subject: UUID, version: int):
    """Only registered domain services emit events, in their own transaction."""
    run(db, """
        INSERT INTO automation_outbox(org_id,id,kind,subject_id,subject_version,actor_id,correlation_id)
        VALUES (:org,:id,:kind,:subject,:version,:actor,:correlation)
        ON CONFLICT (org_id,kind,subject_id,subject_version) DO NOTHING
    """, **actor.bindings(), id=uuid4(), kind=kind, subject=subject, version=version,
        correlation=actor.correlation)
