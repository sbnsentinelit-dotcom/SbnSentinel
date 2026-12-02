"""MS-002 financial authorization using real logins and disposable, synthetic tenants."""
import hashlib
import hmac
from types import SimpleNamespace

from test_ms001_foundation import API, _audit, _db_user, _h, _tag, client, platform, two_orgs  # noqa: F401
from app.db.database import SessionLocal
from app.models.billing import Invoice, Subscription


def clinic_login(tenant):
    email = f"finance-{_tag()}@sentinel-test.com"
    _db_user(email, "Clinic Administrator", org_id=tenant["org"], clinic_id=tenant["clinics"][0])
    return _h(email)


def test_report_reads_snapshots_and_exports(two_orgs, platform):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    clinic = clinic_login(a)
    base = API + "/financial-reports"
    for route in ("summary", "payer-summary", "claim-register", "unpaid-lines", "denials",
                  "reconciliation", "ageing", "completeness", "daily-receipts"):
        assert client.get(f"{base}/{route}", headers=clinic).status_code == 200
        assert client.get(f"{base}/{route}", headers=a["h"], params={"clinic_id": a["clinics"][1]}).status_code == 200
        assert client.get(f"{base}/{route}", headers=clinic, params={"clinic_id": a["clinics"][1]}).status_code == 404
        assert client.get(f"{base}/{route}", headers=b["h"], params={"clinic_id": a["clinics"][0]}).status_code == 404
    target = {"clinic_id": a["clinics"][0], "report_code": "FR01"}
    assert client.get(base + "/summary", headers=platform).status_code == 400
    assert client.get(base + "/summary", headers=platform, params=target).status_code == 200
    assert client.post(base + "/snapshot", headers=platform, params=target).status_code == 403
    assert client.post(base + "/snapshot", headers=b["h"], params=target).status_code == 404
    snap = client.post(base + "/snapshot", headers=clinic, params=target).json()["snapshot_id"]
    missing = client.get(base + "/export/missing-synthetic-snapshot/csv", headers=clinic, params=target)
    assert missing.status_code == 404 and missing.json() == {"detail": "Not found"}
    url = f"{base}/export/{snap}/csv"
    assert a["clinics"][0] in client.get(url, headers=a["h"]).text
    assert client.get(url, headers=clinic).status_code == 200
    assert client.get(url, headers=b["h"]).status_code == 404
    assert client.get(url, headers=platform, params={"org_id": a["org"]}).status_code == 403
    assert _audit("PERMISSION_DENIED", org_id=b["org"], target_id=snap)
    for role in ("Staff User", "Operations Manager", "Unassigned", "unknown"):
        email = f"finance-{_tag()}@sentinel-test.com"
        _db_user(email, role, org_id=a["org"], clinic_id=a["clinics"][0])
        headers = _h(email)
        assert client.get(base + "/summary", headers=headers).status_code == 403
        assert client.get(url, headers=headers).status_code == 403
    # Owner-approved grant matrix (2026-12-02): Practice Manager reads, snapshots and exports its own
    # clinic's reports; the Read-Only Auditor reads its organization's reports and changes nothing.
    email = f"finance-{_tag()}@sentinel-test.com"
    _db_user(email, "Practice Manager", org_id=a["org"], clinic_id=a["clinics"][0])
    practice = _h(email)
    assert client.get(base + "/summary", headers=practice).status_code == 200
    assert client.get(base + "/summary", headers=practice, params={"clinic_id": a["clinics"][1]}).status_code == 404
    assert client.get(base + "/summary", headers=practice, params={"clinic_id": b["clinics"][0]}).status_code == 404
    assert client.get(url, headers=practice).status_code == 200
    assert client.post(base + "/snapshot", headers=practice, params=target).status_code == 200
    email = f"finance-{_tag()}@sentinel-test.com"
    _db_user(email, "Read-Only Auditor", org_id=a["org"])
    auditor = _h(email)
    for clinic_id in a["clinics"]:
        assert client.get(base + "/summary", headers=auditor, params={"clinic_id": clinic_id}).status_code == 200
    assert client.get(base + "/summary", headers=auditor, params={"clinic_id": b["clinics"][0]}).status_code == 404
    assert client.get(url, headers=auditor).status_code == 403
    assert client.post(base + "/snapshot", headers=auditor, params=target).status_code == 403


def test_empty_billing_and_isolated_reads_writes(two_orgs, platform):  # noqa: F811
    a, b = two_orgs["A"], two_orgs["B"]
    path = API + "/billing"
    clinic = clinic_login(a)
    with SessionLocal() as db:
        old = Invoice(id="legacy-" + _tag(), amount=199, status="Paid")
        db.add(old)
        db.commit()
        old_id = old.id
        counts = (db.query(Invoice).count(), db.query(Subscription).count())
    for _ in range(2):
        assert client.get(path + "/invoices", headers=a["h"]).json() == []
        sub = client.get(path + "/subscription", headers=a["h"]).json()
        assert sub["plan_id"] is None and sub["payment_card"] is None and sub["renewal_date"] is None
    with SessionLocal() as db:
        assert counts == (db.query(Invoice).count(), db.query(Subscription).count())
        assert db.get(Invoice, old_id).org_id is None
    assert client.get(f"{path}/invoices/{old_id}/download", headers=a["h"]).status_code == 404
    assert client.get(path + "/invoices", headers=clinic).status_code == 403
    assert client.get(path + "/invoices", headers=a["h"], params={"org_id": b["org"]}).status_code == 404
    assert client.get(path + "/invoices", headers=platform).status_code == 400
    assert client.get(path + "/invoices", headers=platform, params={"org_id": a["org"]}).json() == []
    assert client.post(path + "/select-plan", headers=platform, params={"org_id": a["org"]},
                       json={"plan_id": "starter"}).status_code == 403
    assert client.post(API + "/settings", headers=clinic, json={"active_plan": "enterprise"}).status_code == 403
    assert client.post(path + "/update-card", headers=a["h"], json={"card_number": "1234"}).status_code == 200
    assert client.get(path + "/subscription", headers=b["h"]).json()["payment_card"] is None
    assert client.post(path + "/select-plan", headers=a["h"], json={"plan_id": "starter"}).status_code == 200
    assert client.get(path + "/subscription", headers=a["h"]).json()["plan_id"] == "starter"
    assert client.get(path + "/invoices", headers=a["h"]).json() == []


def test_only_matching_captured_payment_activates_once(two_orgs, monkeypatch):  # noqa: F811
    import json
    from app.api.v1.endpoints import billing
    a, b = two_orgs["A"], two_orgs["B"]
    path = API + "/billing"
    order, payment_id = "o-" + _tag(), "p-" + _tag()
    payment = {"id": payment_id, "order_id": order, "currency": "USD", "amount": 19900, "status": "authorized"}
    gateway = SimpleNamespace(order=SimpleNamespace(create=lambda data: {"id": order}),
                              payment=SimpleNamespace(fetch=lambda _: payment),
                              utility=SimpleNamespace(verify_payment_signature=lambda _: None))
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    assert client.post(path + "/select-plan", headers=a["h"], json={"plan_id": "professional"}).status_code == 503
    monkeypatch.setattr(billing, "provider", lambda: ("test", gateway))
    invoice = client.post(path + "/select-plan", headers=a["h"], json={"plan_id": "professional"}).json()
    assert invoice["status"] == "Pending"
    verify = {"razorpay_order_id": order, "razorpay_payment_id": payment_id, "razorpay_signature": "test"}
    assert client.post(path + "/verify-payment", headers=b["h"], json=verify).status_code == 404
    assert client.post(path + "/verify-payment", headers=a["h"], json=verify).json()["status"] == "Pending"
    assert client.get(path + "/subscription", headers=a["h"]).json()["plan_id"] is None
    payment.update(status="captured", amount=100)
    assert client.post(path + "/verify-payment", headers=a["h"], json=verify).status_code == 409
    payment["amount"] = 19900
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "isolated-provider-test")
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": payment}}}).encode()
    sig = hmac.new(b"isolated-provider-test", body, hashlib.sha256).hexdigest()
    assert client.post(path + "/webhook", content=body).status_code == 400
    for _ in range(2):
        assert client.post(path + "/webhook", content=body, headers={"x-razorpay-signature": sig}).status_code == 200
    assert client.post(path + "/verify-payment", headers=a["h"], json=verify).json()["status"] == "Paid"
    assert len(_audit("BILLING_PAYMENT_CAPTURED", target_id=invoice["invoice_id"])) == 1
    assert client.get(path + "/subscription", headers=a["h"]).json()["plan_id"] == "professional"
    rows = client.get(path + "/invoices", headers=a["h"]).json()
    assert [(r["amount"], r["status"]) for r in rows] == [(199, "Paid")]
    url = path + "/invoices/" + rows[0]["id"] + "/download"
    assert client.get(url, headers=b["h"]).status_code == 404
    assert client.get(url, headers=a["h"]).content.startswith(b"%PDF")
