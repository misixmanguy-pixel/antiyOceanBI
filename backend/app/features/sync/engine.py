"""Dual-engine report & Feiyu clue sync engine with window prefetch and ID_FIELDS idempotent upsert."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.ads import CreativeMaterial
from app.models.crm_leads import UnifiedLead
from app.models.platform import AdAccount, AppCredential, OAuthToken
from app.models.reports import ReportAccountDaily, ReportMaterialDaily
from app.ocean_client.ad_v3 import OceanAdV3Client
from app.ocean_client.feiyu_capi import FeiyuAndCapiClient
from app.ocean_client.qianchuan import QianchuanClient
from app.utils.crypto_feiyu import decrypt_feiyu_field, hash_contact, mask_contact
from app.utils.security import decrypt_secret


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_stat_date(raw: Any) -> date:
    text = str(raw or "").strip()[:10]
    return date.fromisoformat(text)


def compute_topic_coverage(
    db: Session,
    account_id: int,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Compare material-level spend sum vs authoritative account-level spend sum (Handbook 06 §1 & 14 §2.2)."""
    acct_cost = float(
        db.execute(
            select(func.coalesce(func.sum(ReportAccountDaily.cost), 0.0)).where(
                ReportAccountDaily.account_id == account_id,
                ReportAccountDaily.stat_date >= start_date,
                ReportAccountDaily.stat_date <= end_date,
            )
        ).scalar()
        or 0.0
    )
    mat_cost = float(
        db.execute(
            select(func.coalesce(func.sum(ReportMaterialDaily.cost), 0.0)).where(
                ReportMaterialDaily.account_id == account_id,
                ReportMaterialDaily.stat_date >= start_date,
                ReportMaterialDaily.stat_date <= end_date,
            )
        ).scalar()
        or 0.0
    )
    coverage_pct = round((mat_cost / acct_cost) * 100.0, 2) if acct_cost > 0 else 100.0
    return {
        "account_id": account_id,
        "account_cost": round(acct_cost, 2),
        "material_cost": round(mat_cost, 2),
        "coverage_pct": coverage_pct,
        "delta": round(acct_cost - mat_cost, 2),
    }


class OceanSyncEngine:
    """
    Executes multi-day report pulls respecting Ocean Engine page_size<=100 limits,
    prefetching existing window rows into memory before idempotent upsert (Handbook 05 §2.6).
    """

    def __init__(
        self,
        *,
        ad_client: OceanAdV3Client | None = None,
        qc_client: QianchuanClient | None = None,
        feiyu_client: FeiyuAndCapiClient | None = None,
    ) -> None:
        self.ad_client = ad_client or OceanAdV3Client()
        self.qc_client = qc_client or QianchuanClient()
        self.feiyu_client = feiyu_client or FeiyuAndCapiClient()

    def sync_account_ad_v3(
        self,
        db: Session,
        account: AdAccount,
        access_token: str,
        start_date: date,
        end_date: date,
    ) -> int:
        settings = get_settings()
        page_size = min(settings.sync_page_size, 100)
        rows_written = 0

        # 1) Account daily (multi-day in single query)
        existing_acct = {
            (r.stat_date, r.data_topic): r
            for r in db.execute(
                select(ReportAccountDaily).where(
                    ReportAccountDaily.account_id == account.id,
                    ReportAccountDaily.stat_date >= start_date,
                    ReportAccountDaily.stat_date <= end_date,
                )
            )
            .scalars()
            .all()
        }
        page = 1
        while True:
            data = self.ad_client.get_custom_report(
                access_token=access_token,
                advertiser_id=account.advertiser_id,
                data_topic="BASIC_DATA",
                dimensions=["stat_time_day"],
                metrics=["stat_cost", "show_cnt", "click_cnt", "convert_cnt"],
                start_time=f"{start_date.isoformat()} 00:00:00",
                end_time=f"{end_date.isoformat()} 23:59:59",
                page=page,
                page_size=page_size,
            )
            raw_rows = data.get("rows") or []
            for item in raw_rows:
                dims = item.get("dimensions") or item
                mets = item.get("metrics") or item
                st_dt = _parse_stat_date(dims.get("stat_time_day") or dims.get("stat_date"))
                key = (st_dt, "BASIC_DATA")
                rec = existing_acct.get(key)
                if rec is None:
                    rec = ReportAccountDaily(
                        account_id=account.id,
                        stat_date=st_dt,
                        data_topic="BASIC_DATA",
                        caliber_tag="ALL",
                    )
                    db.add(rec)
                    existing_acct[key] = rec
                rec.cost = round(float(mets.get("stat_cost") or 0.0), 2)
                rec.impressions = int(mets.get("show_cnt") or 0)
                rec.clicks = int(mets.get("click_cnt") or 0)
                rec.conversions = int(mets.get("convert_cnt") or 0)
                rows_written += 1

            page_info = data.get("page_info") or {}
            total_page = int(page_info.get("total_page") or 1)
            if not raw_rows or page >= total_page:
                break
            page += 1

        # 2) Material daily (multi-day in single query)
        existing_mat = {
            (r.material_id, r.platform_project_id, r.stat_date, r.data_topic): r
            for r in db.execute(
                select(ReportMaterialDaily).where(
                    ReportMaterialDaily.account_id == account.id,
                    ReportMaterialDaily.stat_date >= start_date,
                    ReportMaterialDaily.stat_date <= end_date,
                )
            )
            .scalars()
            .all()
        }
        page = 1
        while True:
            data = self.ad_client.get_custom_report(
                access_token=access_token,
                advertiser_id=account.advertiser_id,
                data_topic="MATERIAL_DATA",
                dimensions=["stat_time_day", "material_id"],
                metrics=["stat_cost", "show_cnt", "click_cnt", "convert_cnt", "play_over_cnt"],
                start_time=f"{start_date.isoformat()} 00:00:00",
                end_time=f"{end_date.isoformat()} 23:59:59",
                page=page,
                page_size=page_size,
            )
            raw_rows = data.get("rows") or []
            for item in raw_rows:
                dims = item.get("dimensions") or item
                mets = item.get("metrics") or item
                mid = str(dims.get("material_id") or "")
                if not mid:
                    continue
                proj_id = str(dims.get("project_id") or "")
                st_dt = _parse_stat_date(dims.get("stat_time_day") or dims.get("stat_date"))
                key = (mid, proj_id, st_dt, "MATERIAL_DATA")
                rec = existing_mat.get(key)
                if rec is None:
                    rec = ReportMaterialDaily(
                        account_id=account.id,
                        material_id=mid,
                        platform_project_id=proj_id,
                        stat_date=st_dt,
                        data_topic="MATERIAL_DATA",
                    )
                    db.add(rec)
                    existing_mat[key] = rec
                rec.cost = round(float(mets.get("stat_cost") or 0.0), 2)
                rec.impressions = int(mets.get("show_cnt") or 0)
                rec.clicks = int(mets.get("click_cnt") or 0)
                rec.conversions = int(mets.get("convert_cnt") or 0)
                rec.play_over = int(mets.get("play_over_cnt") or 0)
                rows_written += 1

                # Ensure CreativeMaterial registry entry exists
                mat_meta = db.execute(
                    select(CreativeMaterial).where(
                        CreativeMaterial.owner_user_id == account.owner_user_id,
                        CreativeMaterial.material_id == mid,
                    )
                ).scalars().first()
                if mat_meta is None:
                    db.add(
                        CreativeMaterial(
                            owner_user_id=account.owner_user_id,
                            material_id=mid,
                            material_md5=str(dims.get("material_md5") or ""),
                            title=str(dims.get("material_name") or mid),
                        )
                    )

            page_info = data.get("page_info") or {}
            total_page = int(page_info.get("total_page") or 1)
            if not raw_rows or page >= total_page:
                break
            page += 1

        db.commit()
        return rows_written

    def sync_account_qianchuan(
        self,
        db: Session,
        account: AdAccount,
        access_token: str,
        start_date: date,
        end_date: date,
    ) -> int:
        rows_written = 0
        existing_acct = {
            (r.stat_date, r.data_topic): r
            for r in db.execute(
                select(ReportAccountDaily).where(
                    ReportAccountDaily.account_id == account.id,
                    ReportAccountDaily.stat_date >= start_date,
                    ReportAccountDaily.stat_date <= end_date,
                )
            )
            .scalars()
            .all()
        }
        adv_data = self.qc_client.get_advertiser_report(
            access_token=access_token,
            advertiser_id=account.advertiser_id,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )
        for item in adv_data.get("list") or []:
            st_dt = _parse_stat_date(item.get("stat_datetime") or item.get("stat_date") or start_date)
            key = (st_dt, "QIANCHUAN_BASIC")
            rec = existing_acct.get(key)
            if rec is None:
                rec = ReportAccountDaily(
                    account_id=account.id,
                    stat_date=st_dt,
                    data_topic="QIANCHUAN_BASIC",
                    caliber_tag="QIANCHUAN_CHENGFANG",
                )
                db.add(rec)
                existing_acct[key] = rec
            rec.cost = round(float(item.get("stat_cost") or 0.0), 2)
            rec.impressions = int(item.get("show_cnt") or 0)
            rec.clicks = int(item.get("click_cnt") or 0)
            rec.conversions = int(item.get("pay_order_count") or 0)
            rec.platform_gmv = round(float(item.get("pay_order_amount") or 0.0), 2)
            rows_written += 1

        existing_mat = {
            (r.material_id, r.platform_project_id, r.stat_date, r.data_topic): r
            for r in db.execute(
                select(ReportMaterialDaily).where(
                    ReportMaterialDaily.account_id == account.id,
                    ReportMaterialDaily.stat_date >= start_date,
                    ReportMaterialDaily.stat_date <= end_date,
                )
            )
            .scalars()
            .all()
        }
        mat_data = self.qc_client.get_material_report(
            access_token=access_token,
            advertiser_id=account.advertiser_id,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
        )
        for item in mat_data.get("list") or []:
            mid = str(item.get("material_id") or "")
            if not mid:
                continue
            st_dt = _parse_stat_date(item.get("stat_datetime") or item.get("stat_date") or start_date)
            key = (mid, "", st_dt, "QIANCHUAN_MATERIAL")
            rec = existing_mat.get(key)
            if rec is None:
                rec = ReportMaterialDaily(
                    account_id=account.id,
                    material_id=mid,
                    platform_project_id="",
                    stat_date=st_dt,
                    data_topic="QIANCHUAN_MATERIAL",
                )
                db.add(rec)
                existing_mat[key] = rec
            rec.cost = round(float(item.get("stat_cost") or 0.0), 2)
            rec.impressions = int(item.get("show_cnt") or 0)
            rec.clicks = int(item.get("click_cnt") or 0)
            rec.platform_gmv = round(float(item.get("pay_order_amount") or 0.0), 2)
            rows_written += 1

        db.commit()
        return rows_written

    def sync_feiyu_clues(
        self,
        db: Session,
        account: AdAccount,
        access_token: str,
        start_date: date,
        end_date: date,
        aes_key: str = "",
    ) -> int:
        settings = get_settings()
        eff_key = aes_key or settings.feiyu_aes_key
        rows_written = 0
        page = 1
        while True:
            data = self.feiyu_client.get_feiyu_clues(
                access_token=access_token,
                advertiser_ids=[account.advertiser_id],
                start_time=f"{start_date.isoformat()} 00:00:00",
                end_time=f"{end_date.isoformat()} 23:59:59",
                page=page,
                page_size=100,
            )
            clues = data.get("list") or []
            for item in clues:
                clue_id = str(item.get("clue_id") or "").strip()
                if not clue_id:
                    continue
                ext_id = f"FEIYU_{clue_id}"
                existing = db.execute(
                    select(UnifiedLead).where(
                        UnifiedLead.owner_user_id == account.owner_user_id,
                        UnifiedLead.external_lead_id == ext_id,
                    )
                ).scalars().first()
                if existing is not None:
                    continue

                raw_tel = str(item.get("telephone") or "")
                if raw_tel and eff_key:
                    try:
                        raw_tel = decrypt_feiyu_field(raw_tel, eff_key)
                    except Exception:
                        pass

                lead_dt = _parse_stat_date(item.get("create_time") or end_date)
                db.add(
                    UnifiedLead(
                        owner_user_id=account.owner_user_id,
                        external_lead_id=ext_id,
                        channel_source="feiyu",
                        clue_id=clue_id,
                        click_id=str(item.get("click_id") or ""),
                        advertiser_id=account.advertiser_id,
                        account_id=account.id,
                        platform_project_id=str(item.get("project_id") or ""),
                        platform_promotion_id=str(item.get("ad_id") or item.get("promotion_id") or ""),
                        material_id=str(item.get("material_id") or item.get("creative_id") or ""),
                        contact_masked=mask_contact(raw_tel),
                        contact_hash=hash_contact(raw_tel),
                        cs_agent_id="feiyu_form",
                        cs_agent_name="飞鱼线索表单",
                        session_opened=True,
                        is_valid_lead=bool(raw_tel),
                        lead_date=lead_dt,
                        opened_at=_utcnow(),
                        valid_lead_at=_utcnow() if raw_tel else None,
                    )
                )
                rows_written += 1

            page_info = data.get("page_info") or {}
            total_page = int(page_info.get("total_page") or 1)
            if not clues or page >= total_page:
                break
            page += 1

        db.commit()
        return rows_written

    def sync_all_bound_accounts(self, db: Session, owner_uid: int) -> dict[str, Any]:
        settings = get_settings()
        t_minus_1 = (datetime.now(timezone.utc) + timedelta(hours=8)).date() - timedelta(days=1)
        accts = db.execute(
            select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
        ).scalars().all()

        total_rows = 0
        details: list[dict[str, Any]] = []
        for acct in accts:
            if not acct.credential_id:
                continue
            tok = db.execute(
                select(OAuthToken).where(OAuthToken.credential_id == acct.credential_id)
            ).scalars().first()
            if tok is None:
                continue
            access_tok = decrypt_secret(tok.access_token_enc)
            if not access_tok or access_tok.startswith("demo-"):
                details.append({"account_id": acct.id, "skipped": "demo_placeholder_token"})
                continue

            latest_dt = db.execute(
                select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id == acct.id)
            ).scalar()
            if latest_dt:
                start_dt = latest_dt - timedelta(days=settings.sync_lookback_days)
            else:
                start_dt = t_minus_1 - timedelta(days=settings.sync_backfill_days - 1)

            if acct.engine_type == "QIANCHUAN":
                cnt = self.sync_account_qianchuan(db, acct, access_tok, start_dt, t_minus_1)
            else:
                cnt = self.sync_account_ad_v3(db, acct, access_tok, start_dt, t_minus_1)
            cnt += self.sync_feiyu_clues(db, acct, access_tok, start_dt, t_minus_1)
            total_rows += cnt
            details.append({"account_id": acct.id, "rows_written": cnt})
        return {"rows_written": total_rows, "accounts": details}
