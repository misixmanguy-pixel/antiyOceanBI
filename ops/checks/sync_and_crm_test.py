"""Acceptance checks for OceanSyncEngine idempotency, Feiyu AES decrypt, cursor pagination, and CRM import/reconcile."""

from __future__ import annotations

import base64
import os
from datetime import date, timedelta

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.features.crm.cursor_client import CursorSnapshotChangedError, iter_cursor_pages
from app.features.sync.engine import OceanSyncEngine, compute_topic_coverage
from app.models.crm_leads import UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportAccountDaily, ReportMaterialDaily


class _MockAdClient:
    def __init__(self, stat_dt: str) -> None:
        self.stat_dt = stat_dt

    def get_custom_report(self, *, data_topic: str, **_kwargs):
        if data_topic == "BASIC_DATA":
            return {
                "rows": [
                    {
                        "dimensions": {"stat_time_day": self.stat_dt},
                        "metrics": {"stat_cost": 888.5, "show_cnt": 12000, "click_cnt": 360, "convert_cnt": 12},
                    }
                ],
                "page_info": {"total_page": 1},
            }
        return {
            "rows": [
                {
                    "dimensions": {"stat_time_day": self.stat_dt, "material_id": "MAT_SYNC_1"},
                    "metrics": {
                        "stat_cost": 888.5,
                        "show_cnt": 12000,
                        "click_cnt": 360,
                        "convert_cnt": 12,
                        "play_over_cnt": 2400,
                    },
                }
            ],
            "page_info": {"total_page": 1},
        }


class _MockQcClient:
    def __init__(self, stat_dt: str) -> None:
        self.stat_dt = stat_dt

    def get_advertiser_report(self, **_kwargs):
        return {
            "list": [
                {
                    "stat_datetime": self.stat_dt,
                    "stat_cost": 450.0,
                    "show_cnt": 8000,
                    "click_cnt": 240,
                    "pay_order_count": 5,
                    "pay_order_amount": 1350.0,
                }
            ]
        }

    def get_material_report(self, **_kwargs):
        return {
            "list": [
                {
                    "stat_datetime": self.stat_dt,
                    "material_id": "MAT_QC_1",
                    "stat_cost": 450.0,
                    "show_cnt": 8000,
                    "click_cnt": 240,
                    "pay_order_amount": 1350.0,
                }
            ]
        }


class _MockFeiyuClient:
    def __init__(self, stat_dt: str, enc_phone: str) -> None:
        self.stat_dt = stat_dt
        self.enc_phone = enc_phone

    def get_feiyu_clues(self, **_kwargs):
        return {
            "list": [
                {
                    "clue_id": "FEIYU_UNIT_01",
                    "click_id": "CLK_UNIT_01",
                    "telephone": self.enc_phone,
                    "material_id": "MAT_SYNC_1",
                    "create_time": f"{self.stat_dt} 10:15:00",
                }
            ],
            "page_info": {"total_page": 1},
        }


def run_sync_and_crm_checks(base_url: str, headers: dict[str, str], db_url: str) -> tuple[bool, str]:
    del db_url  # Engine unit tests use an isolated in-memory SQLite DB; HTTP tests hit live ephemeral server.
    checks = 0

    # 1. OceanSyncEngine idempotency & Feiyu AES-256-GCM decrypt + topic coverage
    raw_key = "0123456789abcdef0123456789abcdef"  # 32-byte UTF-8 key
    nonce = os.urandom(12)
    ct = AESGCM(raw_key.encode("utf-8")).encrypt(nonce, b"13800138000", None)
    enc_phone = base64.b64encode(nonce + ct).decode("ascii")

    stat_dt = (date.today() - timedelta(days=1)).isoformat()
    sync_engine = OceanSyncEngine(
        ad_client=_MockAdClient(stat_dt),
        qc_client=_MockQcClient(stat_dt),
        feiyu_client=_MockFeiyuClient(stat_dt, enc_phone),
    )
    mem_eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(mem_eng)
    LocalSess = sessionmaker(bind=mem_eng)
    with LocalSess() as s:
        a_ad = AdAccount(owner_user_id=1, advertiser_id="9001", advertiser_name="MockAD", engine_type="AD_V3", is_enabled=True)
        a_qc = AdAccount(owner_user_id=1, advertiser_id="9002", advertiser_name="MockQC", engine_type="QIANCHUAN", is_enabled=True)
        s.add_all([a_ad, a_qc])
        s.commit()
        s.refresh(a_ad)
        s.refresh(a_qc)

        d_obj = date.fromisoformat(stat_dt)
        sync_engine.sync_account_ad_v3(s, a_ad, "tok-ad", d_obj, d_obj)
        sync_engine.sync_account_ad_v3(s, a_ad, "tok-ad", d_obj, d_obj)
        sync_engine.sync_account_qianchuan(s, a_qc, "tok-qc", d_obj, d_obj)
        sync_engine.sync_feiyu_clues(s, a_ad, "tok-ad", d_obj, d_obj, aes_key=raw_key)
        sync_engine.sync_feiyu_clues(s, a_ad, "tok-ad", d_obj, d_obj, aes_key=raw_key)

        assert s.execute(select(func.count(ReportAccountDaily.id))).scalar() == 2
        assert s.execute(select(func.count(ReportMaterialDaily.id))).scalar() == 2
        lead = s.execute(select(UnifiedLead)).scalars().all()
        assert len(lead) == 1 and lead[0].contact_masked == "138****8000", f"unexpected masked: {lead}"
        cov = compute_topic_coverage(s, a_ad.id, d_obj, d_obj)
        assert cov["coverage_pct"] == 100.0, f"coverage mismatch: {cov}"
        checks += 4

    # 2. Cursor pagination loop & snapshot invalidation restart
    calls: list[str | None] = []
    restarted = False

    def _fetch(cursor: str | None):
        nonlocal restarted
        calls.append(cursor)
        if cursor is None:
            return {"items": [], "next_cursor": "c2"}  # empty items + non-empty cursor must NOT stop!
        if cursor == "c2" and not restarted:
            restarted = True
            raise CursorSnapshotChangedError("snapshot changed")
        if cursor == "c2":
            return {"items": [{"id": 1}, {"id": 2}], "next_cursor": None}
        raise AssertionError(f"unexpected cursor {cursor}")

    pages = list(iter_cursor_pages(_fetch))
    assert sum(len(p) for p in pages) == 2 and restarted, f"cursor check failed: {pages}, {calls}"
    checks += 1

    # 3. Live CRM CSV import + ROI cache invalidation + monthly reconcile
    with httpx.Client(base_url=base_url, headers=headers, timeout=20.0) as c:
        meta = c.get("/api/v1/effect/meta").json()
        cost_latest = meta["cost_latest"]

        before_sum = c.get("/api/v1/effect/summary", params={"days": 30, "dims": ["material"], "page_size": 20}).json()
        before_first = before_sum["summary"]["paid_first_amount"]

        csv_payload = "\n".join(
            [
                "external_order_id,customer_id,amount_yuan,buy_date,lead_date,material_id,contact",
                f"ORD_SYNC_1,CUST_CRM_V3,1000.00,{cost_latest},{cost_latest},MAT_1001,13988887777",
                f"ORD_SYNC_2,CUST_CRM_V3,500.00,{cost_latest},{cost_latest},MAT_1001,13988887777",
            ]
        )
        imp1 = c.post("/api/v1/crm/orders/import", json={"csv_text": csv_payload})
        assert imp1.status_code == 200, f"import failed: {imp1.status_code} {imp1.text}"
        d1 = imp1.json()
        assert d1["imported_rows"] == 2 and d1["customers_recalculated"] == 1

        after_sum = c.get("/api/v1/effect/summary", params={"days": 30, "dims": ["material"], "page_size": 20}).json()
        after_first = after_sum["summary"]["paid_first_amount"]
        assert abs((after_first - before_first) - 1000.0) < 0.02, f"cache/first order delta mismatch: {before_first} -> {after_first}"

        # Idempotent re-import must not double count
        imp2 = c.post("/api/v1/crm/orders/import", json={"csv_text": csv_payload})
        assert imp2.status_code == 200
        after_reimport = c.get("/api/v1/effect/summary", params={"days": 30, "dims": ["material"], "page_size": 20}).json()
        assert abs(after_reimport["summary"]["paid_first_amount"] - after_first) < 0.02

        rec_r = c.get("/api/v1/crm/reconcile")
        assert rec_r.status_code == 200
        items = rec_r.json()["items"]
        assert items, "reconcile empty"
        for m in items:
            by_attr = round(m["paid_amount"] + m["organic_amount"] + m["unattributed_amount"], 2)
            by_type = round(m["first_amount"] + m["renewal_amount"], 2)
            assert abs(m["total_amount"] - by_attr) < 0.02, f"attr reconcile mismatch: {m}"
            assert abs(m["total_amount"] - by_type) < 0.02, f"type reconcile mismatch: {m}"
        checks += 4

    return True, f"sync_and_crm verified ({checks} assertions: engine idempotency, Feiyu AES, cursor restart, CRM import + reconcile)"
