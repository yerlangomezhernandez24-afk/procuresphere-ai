"""Release acceptance for live authorization and fail-closed integration contracts."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_enterprise import NORTH, purchase
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_enterprise import web as web
from test_sourcing import API, error

from app.enterprise import requisitions
from app.integration.security import Identity
from app.integration.worker import send


def test_revoked_membership_and_session_block_existing_clients(web, isolated):
    new, accounts = web
    _, owner, _ = isolated
    admin, requester, supplier = new("admin"), new("requester", NORTH), new("vendor_atlas", NORTH)
    assert requester.post(API+"/requisitions",json=purchase()).status_code==201
    with owner.begin() as db:
        db.execute(text("""UPDATE memberships SET active=false WHERE org_id=:org AND user_id=
                        (SELECT id FROM users WHERE email=:email)"""),{"org":NORTH,"email":accounts["requester"]["email"]})
        db.execute(text("""UPDATE supplier_memberships SET active=false WHERE org_id=:org AND user_id=
                        (SELECT id FROM users WHERE email=:email)"""),{"org":NORTH,"email":accounts["vendor_atlas"]["email"]})
    try:
        error(requester.post(API+"/requisitions",json=purchase()),403,"organization_forbidden")
        error(supplier.get(API+"/supplier-portal/rfqs"),403,"organization_forbidden")
        health=admin.get(API+"/health")
        assert health.headers["x-content-type-options"]=="nosniff"
        assert health.headers["x-frame-options"]=="DENY"
        assert health.headers["referrer-policy"]=="no-referrer"
        assert admin.post(API+"/auth/logout",json={}).status_code==204
        error(admin.get(API+"/integration/metrics"),401,"unauthenticated")
    finally:
        with owner.begin() as db:
            db.execute(text("""UPDATE memberships SET active=true WHERE org_id=:org AND user_id=
                            (SELECT id FROM users WHERE email=:email)"""),{"org":NORTH,"email":accounts["requester"]["email"]})
            db.execute(text("""UPDATE supplier_memberships SET active=true WHERE org_id=:org AND user_id=
                            (SELECT id FROM users WHERE email=:email)"""),{"org":NORTH,"email":accounts["vendor_atlas"]["email"]})


def test_membership_revocation_serializes_with_an_in_flight_write(web, isolated, monkeypatch):
    new, accounts = web
    _, owner, _ = isolated
    requester = new("requester", NORTH)
    scope = {"org": NORTH, "email": accounts["requester"]["email"]}
    change = text("""
        UPDATE memberships SET active=:active WHERE org_id=:org AND user_id=
        (SELECT id FROM users WHERE email=:email)
    """)
    reached = Event()
    release = Event()
    original_audit = requisitions.audit

    def hold_audit(*args, **kwargs):
        reached.set()
        assert release.wait(10)
        return original_audit(*args, **kwargs)

    monkeypatch.setattr(requisitions, "audit", hold_audit)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(requester.post, API + "/requisitions", json=purchase())
            try:
                assert reached.wait(10)
                with pytest.raises(DBAPIError) as blocked, owner.begin() as db:
                    db.execute(text("SET LOCAL lock_timeout='250ms'"))
                    db.execute(change, {**scope, "active": False})
                assert blocked.value.orig.sqlstate == "55P03"
            finally:
                release.set()
            assert request.result(timeout=10).status_code == 201
        with owner.begin() as db:
            assert db.execute(change, {**scope, "active": False}).rowcount == 1
        error(requester.post(API + "/requisitions", json=purchase()), 403, "organization_forbidden")
    finally:
        with owner.begin() as db:
            db.execute(change, {**scope, "active": True})


def test_worker_requires_signed_ack_and_preeffect_rejection(monkeypatch):
    from app.integration import worker

    identity=Identity(UUID(NORTH),uuid4(),1,uuid4())
    row={"org_id":identity.org,"connector_id":identity.connector,"credential_version":identity.version,
          "id":identity.message,"body":b'{"synthetic":true}'}
    monkeypatch.setattr(worker,"vault",lambda: bytes(32))
    for status in (200,422):
        monkeypatch.setattr(worker,"exchange",lambda *args, status=status: (status, b"{}", {}))
        assert send(row)==("INVALID_ACK",status,None)
