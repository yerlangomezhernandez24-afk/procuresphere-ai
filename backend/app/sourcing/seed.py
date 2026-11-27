from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from ..enterprise.auth import HASHER
from ..enterprise.core import one, run
from .common import packed

DEMO_SUPPLIERS = {
    "vendor_atlas": ("northstar", "Atlas Circuit Labs", "ATLAS-01"),
    "vendor_beacon": ("northstar", "Beacon Peripheral Works", "BEACON-02"),
    "vendor_cedar": ("northstar", "Cedar Node Supply", "CEDAR-03"),
    "vendor_pacific": ("pacific", "Summit Terminal Parts", "SUMMIT-04"),
}


def seed_suppliers(db: Session, demo: dict, sample_id: Callable[[str], UUID]) -> None:
    for alias, (slug, name, code) in DEMO_SUPPLIERS.items():
        org = sample_id(slug)
        supplier_id = sample_id("supplier/" + alias)
        buyer = sample_id("account/" + ("procurement" if slug == "northstar" else "admin"))
        company = one(db, """
            INSERT INTO suppliers(org_id,id,code,legal_name,trade_name,tax_id,country,currency,profile,created_by,state)
            VALUES (:org,:id,:code,:name,:name,:tax,'CR','USD',CAST(:profile AS jsonb),:actor,'ACTIVE')
            ON CONFLICT (org_id,id) DO NOTHING RETURNING *
        """, org=org, id=supplier_id, code=code, name=name, tax="SYN-" + code,
            profile=packed({
                "categories": ["Equipamiento tecnológico"],
                "contacts": [{"name": "Mesa comercial", "email": demo[alias]["email"], "phone": "+1-202-555-0144"}],
                "documents": [{"title": "Constancia de homologación sintética", "kind": "REGISTRATION", "reference": code}],
                "commercial_terms": "Cotización local", "delivery_terms": "Entrega en sede indicada",
                "payment_terms": "30 días informativos",
            }), actor=buyer)
        if company:
            run(db, """
                INSERT INTO supplier_revisions(org_id,supplier_id,version,actor_id,state,reason,snapshot)
                VALUES (:org,:id,1,:actor,'ACTIVE','Homologación sintética inicial',CAST(:data AS jsonb))
            """, org=org, id=supplier_id, actor=buyer, data=packed(company))
        user_id = sample_id("account/" + alias)
        if not one(db, "SELECT id FROM users WHERE id=:id", id=user_id):
            run(db, """
                INSERT INTO users(id,email,name,password_hash,principal_kind)
                VALUES (:id,:email,:name,:password,'supplier')
            """, id=user_id, email=demo[alias]["email"], name=name, password=HASHER.hash(demo[alias]["password"]))
        run(db, """
            INSERT INTO supplier_memberships(org_id,user_id,supplier_id) VALUES (:org,:user,:supplier)
            ON CONFLICT (org_id,user_id) DO NOTHING
        """, org=org, user=user_id, supplier=supplier_id)
