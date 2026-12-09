"""Seed realistic synthetic multi-engine dataset for dev, ROI invariants, automation safety, and UI smoke."""

from __future__ import annotations

import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bootstrap import ensure_bootstrap
from app.database import SessionLocal
from app.models.ads import AdProject, AdPromotion, CreativeMaterial
from app.models.auth import User
from app.models.automation import AutomationRule
from app.models.crm_leads import CapiEventLog, CrmOrder, CrmSyncState, UnifiedLead
from app.models.operations import BatchBuildTask, OperationHistory
from app.models.platform import (
    AdAccount,
    AppCredential,
    OAuthToken,
    Project,
    TokenKeepaliveConfig,
    TokenRefreshLog,
)
from app.models.reports import (
    ReportAccountDaily,
    ReportMaterialDaily,
    ReportRealtimeSnapshot,
    SyncTask,
)
from app.utils.crypto_feiyu import hash_contact, mask_contact
from app.utils.security import encrypt_secret, hash_password, normalize_email


def seed_demo_data(db: Session, *, admin_email: str = "admin@antiy.local", admin_password: str = "AdminPass123") -> dict:
    ws = ensure_bootstrap(db)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today_local = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    t_minus_1 = today_local - timedelta(days=1)

    admin = db.execute(select(User).where(User.email == normalize_email(admin_email))).scalars().first()
    if admin is None:
        admin = User(
            workspace_id=ws.id,
            email=normalize_email(admin_email),
            display_name="演示管理员",
            password_hash=hash_password(admin_password),
            role="admin",
            perm_pages=None,
            perm_accounts=None,
            is_active=True,
            must_change_password=False,
        )
        db.add(admin)
        db.flush()
    ws.owner_user_id = admin.id
    owner_uid = admin.id
    db.commit()

    ensure_bootstrap(db)

    # Check if already seeded
    existing_accts = db.execute(select(AdAccount).where(AdAccount.owner_user_id == owner_uid)).scalars().all()
    if existing_accts:
        return {"seeded": False, "reason": "already_seeded", "owner_uid": owner_uid}

    # 1. Projects
    proj1 = Project(owner_user_id=owner_uid, name="核心训练营（AD线索）", description="抖音信息流私信加微转化线")
    proj2 = Project(owner_user_id=owner_uid, name="抖店矩阵（千川乘方）", description="直播带货与商品卡全域投放")
    proj_empty = Project(owner_user_id=owner_uid, name="空项目占位", description="用于验证空项目筛选必返回0行")
    db.add_all([proj1, proj2, proj_empty])
    db.flush()

    # 2. App Credentials + Tokens
    cred_ad = AppCredential(
        owner_user_id=owner_uid,
        name="巨量AD主体凭证A",
        platform_type="OCEAN_AD",
        app_id="1800000001",
        app_secret_enc=encrypt_secret("demo-placeholder-secret"),
        redirect_uri="http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
        last_verified_at=now,
        last_verify_status="ok",
    )
    cred_qc = AppCredential(
        owner_user_id=owner_uid,
        name="千川电商主体凭证B",
        platform_type="QIANCHUAN",
        app_id="1800000002",
        app_secret_enc=encrypt_secret("demo-placeholder-secret"),
        redirect_uri="http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
        last_verified_at=now,
        last_verify_status="ok",
    )
    db.add_all([cred_ad, cred_qc])
    db.flush()

    db.add_all(
        [
            OAuthToken(
                credential_id=cred_ad.id,
                subject_key="default",
                access_token_enc=encrypt_secret("demo-access-token-ad"),
                refresh_token_enc=encrypt_secret("demo-refresh-token-ad"),
                expires_at=now + timedelta(hours=20),
                refresh_expires_at=now + timedelta(days=28),
                last_refreshed_at=now,
            ),
            OAuthToken(
                credential_id=cred_qc.id,
                subject_key="default",
                access_token_enc=encrypt_secret("demo-access-token-qc"),
                refresh_token_enc=encrypt_secret("demo-refresh-token-qc"),
                expires_at=now + timedelta(hours=18),
                refresh_expires_at=now + timedelta(days=25),
                last_refreshed_at=now,
            ),
        ]
    )

    # 3. Four Ad Accounts (2 AD_V3, 2 QIANCHUAN) + 1 disabled account
    accts = [
        AdAccount(
            owner_user_id=owner_uid,
            credential_id=cred_ad.id,
            advertiser_id="17001001",
            advertiser_name="巨量线索一户",
            engine_type="AD_V3",
            internal_name="一户-高意向私信",
            manager_name="张明",
            project_id=proj1.id,
            is_enabled=True,
            balance_yuan=48500.50,
            active_quota_used=38,
            active_quota_limit=100,
        ),
        AdAccount(
            owner_user_id=owner_uid,
            credential_id=cred_ad.id,
            advertiser_id="17001002",
            advertiser_name="巨量线索二户",
            engine_type="AD_V3",
            internal_name="二户-智擎UBL",
            manager_name="李娜",
            project_id=proj1.id,
            is_enabled=True,
            balance_yuan=22100.00,
            active_quota_used=24,
            active_quota_limit=100,
        ),
        AdAccount(
            owner_user_id=owner_uid,
            credential_id=cred_qc.id,
            advertiser_id="29002001",
            advertiser_name="千川乘方旗舰户",
            engine_type="QIANCHUAN",
            internal_name="千川-乘方直播",
            manager_name="张明",
            project_id=proj2.id,
            is_enabled=True,
            balance_yuan=63400.00,
            active_quota_used=12,
            active_quota_limit=50,
        ),
        AdAccount(
            owner_user_id=owner_uid,
            credential_id=cred_qc.id,
            advertiser_id="29002002",
            advertiser_name="千川全域短视频户",
            engine_type="QIANCHUAN",
            internal_name="千川-全域商品",
            manager_name="王磊",
            project_id=proj2.id,
            is_enabled=True,
            balance_yuan=15200.00,
            active_quota_used=9,
            active_quota_limit=50,
        ),
        AdAccount(
            owner_user_id=owner_uid,
            credential_id=cred_ad.id,
            advertiser_id="17009999",
            advertiser_name="停用测试户",
            engine_type="AD_V3",
            internal_name="停用历史户",
            manager_name="李娜",
            project_id=proj1.id,
            is_enabled=False,
            balance_yuan=0.0,
        ),
    ]
    db.add_all(accts)
    db.flush()
    enabled_accts = [a for a in accts if a.is_enabled]

    # 4. Ad Projects & Promotions
    promos = []
    for idx, a in enumerate(enabled_accts):
        ap = AdProject(
            account_id=a.id,
            platform_project_id=f"P{a.advertiser_id}01",
            name=f"{a.internal_name}-主投项目",
            engine_type=a.engine_type,
            delivery_mode="CHENGFANG" if a.engine_type == "QIANCHUAN" else "UBL",
            daily_budget_yuan=3000.0 + idx * 500,
            target_roi=2.4 if a.engine_type == "QIANCHUAN" else None,
        )
        db.add(ap)
        db.flush()
        pr = AdPromotion(
            account_id=a.id,
            ad_project_id=ap.id,
            platform_promotion_id=f"AD{a.advertiser_id}99",
            name=f"{a.internal_name}-自动盯盘单元",
            status="ENABLE",
            learning_status="LEARNED",
            budget_yuan=1500.0 + idx * 200,
            bid_yuan=65.0,
            target_roi=2.4 if a.engine_type == "QIANCHUAN" else None,
        )
        db.add(pr)
        promos.append(pr)
    db.flush()

    # 5. 18 Creative Materials (realistic distribution: burst/rising/steady/decay/new_rise/stopped + shared MD5)
    rng = random.Random(20261208)
    directors = ["陈导", "林编导", "周策划"]
    editors = ["阿杰", "小敏", "浩然"]
    titles = [
        "为什么90%的人做抖音投流都在白烧钱？3步算出真实ROI",
        "实战拆解：直播间千川乘方切换前后怎么稳住投产",
        "客服私信30秒必回话术模板，加微率直接翻倍",
        "别再只看点击率了！真实后端续费率才是护城河",
        "新手避坑：线索通表单和小风车转化差在哪",
        "高客单引流企微获客助手实操全流程演示",
        "老素材重启指南：这条视频停投后依然跑出1.9投产",
        "三天起量新星素材：前3秒痛点提问实拍口播",
        "千川全域vs乘方实测对比：达人佣金怎么算进ROI",
        "如何用自动化规则防止夜间计划跑飞超成本",
        "编导必看：15秒信息流高完播镜头语言拆解",
        "高净值客户成交周期P90实测：为什么新素材别急着砍",
        "零门槛搭建多账户BI看板，彻底告别Excel对账",
        "爆款复刻脚本：同一条视频在不同账户怎么洗流量",
        "评论区关键词拦截+私信卡片，线索成本降38%",
        "2026抖音电商乘方升级避坑与净成交对账实录",
        "新素材测投第2天起量加速，点击率4.8%",
        "停投老爆款回顾：上月单日消耗破万代表作",
    ]
    materials = []
    for i in range(18):
        md5_val = f"md5_asset_{i % 14:02d}"  # intentionally share MD5 across 4 variants to test MD5 aggregation
        mat = CreativeMaterial(
            owner_user_id=owner_uid,
            material_id=f"MAT_{1001 + i}",
            material_md5=md5_val,
            title=titles[i],
            media_type="VIDEO",
            cover_url="https://example.invalid/cover.jpg",
            director=directors[i % len(directors)],
            editor=editors[i % len(editors)],
            actor="主讲老师",
        )
        db.add(mat)
        materials.append(mat)
    db.flush()

    # 6. 30 Days of Daily Reports (ending at t_minus_1 so data_gap_days == 0)
    for d_offset in range(29, -1, -1):
        stat_dt = t_minus_1 - timedelta(days=d_offset)
        for a_idx, a in enumerate(enabled_accts):
            acct_cost = 0.0
            acct_imp = 0
            acct_clk = 0
            acct_gmv = 0.0
            acct_leads = 0

            # Each account runs subset of materials with distinct curves
            for m_idx, mat in enumerate(materials):
                if (m_idx + a_idx) % 2 != 0 and m_idx >= 6:
                    continue
                # Behavior archetypes:
                # 0-3: top steady/burst; 4-7: rising/new_rise (only recent 3-6 days!); 8-11: zero-order cost burn; 12-15: stopped past winners; 16-17: steady
                if m_idx in (4, 5, 6, 7) and d_offset > 5:
                    # 新起量素材：仅近 5 天才有消耗，用于测试 P90 成熟期「新」标
                    continue
                if m_idx in (12, 13, 14, 15) and d_offset < 8:
                    # 曾经爆过：近 7 天已停投
                    continue

                base = 420.0 if m_idx < 4 else (160.0 if m_idx in (4, 5, 6, 7) else 85.0)
                if m_idx in (0, 1) and d_offset < 7:
                    base *= 2.1  # burst
                if m_idx in (4, 5) and d_offset < 3:
                    base *= 1.9  # accelerating new star
                c = round(base * rng.uniform(0.85, 1.15), 2)
                imp = int(c * rng.uniform(32, 48))
                clk = max(1, int(imp * rng.uniform(0.024, 0.045)))
                p3s = int(imp * rng.uniform(0.18, 0.36))
                pover = int(imp * rng.uniform(0.05, 0.14))
                pl = max(0, int(c / rng.uniform(55, 95)))
                pgmv = round(c * rng.uniform(1.8, 3.2), 2) if a.engine_type == "QIANCHUAN" else 0.0

                db.add(
                    ReportMaterialDaily(
                        account_id=a.id,
                        material_id=mat.material_id,
                        platform_project_id=f"P{a.advertiser_id}01",
                        stat_date=stat_dt,
                        data_topic="MATERIAL_DATA",
                        cost=c,
                        impressions=imp,
                        clicks=clk,
                        play_3s=p3s,
                        play_over=pover,
                        conversions=pl,
                        platform_leads=pl,
                        platform_gmv=pgmv,
                        likes=int(imp * 0.008),
                        comments=int(imp * 0.002),
                        shares=int(imp * 0.001),
                    )
                )
                acct_cost += c
                acct_imp += imp
                acct_clk += clk
                acct_gmv += pgmv
                acct_leads += pl

            # Add ~3% unattributed/platform-only account cost difference to realistically test coverage reconciliation (~97%)
            extra_c = round(acct_cost * 0.03, 2)
            db.add(
                ReportAccountDaily(
                    account_id=a.id,
                    stat_date=stat_dt,
                    data_topic="BASIC_DATA",
                    caliber_tag="QIANCHUAN_CHENGFANG" if a.engine_type == "QIANCHUAN" else "ALL",
                    cost=round(acct_cost + extra_c, 2),
                    impressions=acct_imp,
                    clicks=acct_clk,
                    conversions=acct_leads,
                    platform_leads=acct_leads,
                    platform_gmv=round(acct_gmv, 2),
                )
            )

    # Today (T) realtime snapshots
    for a in enabled_accts:
        db.add(
            ReportRealtimeSnapshot(
                account_id=a.id,
                stat_date=today_local,
                sampled_at=now,
                source_type="RDS_PUSH",
                cost=round(rng.uniform(800, 2200), 2),
                impressions=rng.randint(25000, 65000),
                clicks=rng.randint(800, 2100),
                conversions=rng.randint(12, 38),
                platform_gmv=round(rng.uniform(2500, 6500), 2) if a.engine_type == "QIANCHUAN" else 0.0,
            )
        )

    # 7. Unified Leads (70 records across AD/Qianchuan & CS agents) + CRM Orders (first + renewal + organic + unattributed)
    cs_agents = [("cs_01", "林悦（企微顾问）"), ("cs_02", "陈思（资深顾问）"), ("cs_ai", "AI获客机器人")]
    created_leads: list[UnifiedLead] = []
    for i in range(70):
        a = enabled_accts[i % len(enabled_accts)]
        # Make materials 8..11 intentionally have 0 orders (zero-order test pool) while 0..7 and 12..15 convert
        mat = materials[i % 8] if i < 55 else materials[12 + (i % 4)]
        lead_dt = t_minus_1 - timedelta(days=rng.randint(0, 25))
        cs_id, cs_name = cs_agents[i % len(cs_agents)]
        is_valid = i % 10 != 9
        is_wecom = is_valid and (i % 4 != 3)
        phone = f"1380013{1000 + i:04d}"
        ld = UnifiedLead(
            owner_user_id=owner_uid,
            external_lead_id=f"EXT_LEAD_{i:04d}",
            channel_source="douyin_im" if i % 3 == 0 else ("cs_saas" if i % 3 == 1 else "feiyu"),
            clue_id=f"CLUE_{90000 + i}",
            click_id=f"CLK_{80000 + i}",
            advertiser_id=a.advertiser_id,
            account_id=a.id,
            platform_project_id=f"P{a.advertiser_id}01",
            material_id=mat.material_id,
            customer_id=f"CUST_{i:04d}",
            contact_masked=mask_contact(phone),
            contact_hash=hash_contact(phone),
            cs_agent_id=cs_id,
            cs_agent_name=cs_name,
            is_ai_handled=(cs_id == "cs_ai"),
            first_response_sec=rng.randint(3, 45),
            session_opened=True,
            is_valid_lead=is_valid,
            is_wecom_added=is_wecom,
            intention_level="high" if is_wecom else "normal",
            lead_date=lead_dt,
            opened_at=now,
            valid_lead_at=now if is_valid else None,
            wecom_added_at=now if is_wecom else None,
        )
        db.add(ld)
        created_leads.append(ld)
    db.flush()

    # Orders: paid first orders + renewal orders + organic + unattributed
    ord_seq = 1
    for i, ld in enumerate(created_leads):
        if not ld.is_wecom_added:
            continue
        if i % 2 == 0:
            buy_dt = min(t_minus_1, ld.lead_date + timedelta(days=rng.choice([0, 1, 2, 3, 5, 10, 19])))
            first_amt = float(rng.choice([1980, 2980, 3980, 5980]))
            db.add(
                CrmOrder(
                    owner_user_id=owner_uid,
                    external_order_id=f"ORD_{ord_seq:05d}",
                    customer_id=ld.customer_id,
                    contact_hash=ld.contact_hash,
                    material_id=ld.material_id,
                    account_id=ld.account_id,
                    attribution_type="paid",
                    lead_date=ld.lead_date,
                    buy_date=buy_dt,
                    amount_yuan=first_amt,
                    is_first_order=True,
                )
            )
            ord_seq += 1
            # Renewal order
            if i % 4 == 0 and buy_dt < t_minus_1:
                ren_dt = min(t_minus_1, buy_dt + timedelta(days=rng.randint(1, 5)))
                db.add(
                    CrmOrder(
                        owner_user_id=owner_uid,
                        external_order_id=f"ORD_{ord_seq:05d}",
                        customer_id=ld.customer_id,
                        contact_hash=ld.contact_hash,
                        material_id=ld.material_id,
                        account_id=ld.account_id,
                        attribution_type="paid",
                        lead_date=ld.lead_date,
                        buy_date=ren_dt,
                        amount_yuan=float(rng.choice([1200, 2400, 3600])),
                        is_first_order=False,
                    )
                )
                ord_seq += 1

    # Organic & Unattributed orders (to verify reconciliation equation total = paid + organic + unattributed!)
    db.add_all(
        [
            CrmOrder(
                owner_user_id=owner_uid,
                external_order_id="ORD_ORG_001",
                customer_id="CUST_ORG_1",
                material_id="ORGANIC_VIDEO_01",
                account_id=None,
                attribution_type="organic",
                lead_date=t_minus_1 - timedelta(days=4),
                buy_date=t_minus_1 - timedelta(days=2),
                amount_yuan=2980.0,
                is_first_order=True,
            ),
            CrmOrder(
                owner_user_id=owner_uid,
                external_order_id="ORD_UNATTR_001",
                customer_id="CUST_UNATTR_1",
                material_id="",
                account_id=None,
                attribution_type="unattributed",
                lead_date=t_minus_1 - timedelta(days=3),
                buy_date=t_minus_1 - timedelta(days=1),
                amount_yuan=1980.0,
                is_first_order=True,
            ),
        ]
    )

    db.add(
        CrmSyncState(
            owner_user_id=owner_uid,
            last_ok_at=now - timedelta(hours=1),
            last_order_date=t_minus_1,
            consecutive_failures=0,
        )
    )

    # 8. CAPI Logs & Sync Task
    for ld in created_leads[:4]:
        db.add(
            CapiEventLog(
                owner_user_id=owner_uid,
                lead_id=ld.id,
                dedup_key=f"{owner_uid}:EVENT_MANAGER:consult_clue:{ld.clue_id}",
                target_channel="EVENT_MANAGER",
                event_type="consult_clue",
                click_id=ld.click_id,
                clue_id=ld.clue_id,
                mode="DRY_RUN",
                status="dry_run",
                dispatched_at=now,
            )
        )

    db.add(
        SyncTask(
            owner_user_id=owner_uid,
            account_id=enabled_accts[0].id,
            task_type="DAILY",
            trigger_source="daily",
            status="success",
            rows_written=420,
            duration_ms=1840,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=2) + timedelta(seconds=2),
        )
    )

    # 9. Automation Rules (ALL default to DRY_RUN or APPROVAL, demonstrating safety first)
    db.add_all(
        [
            AutomationRule(
                owner_user_id=owner_uid,
                name="超成本无留资止损保护",
                engine_type="AD_V3",
                target_scope="PROMOTION",
                metric_name="valid_lead_cost",
                operator="GT",
                threshold_value=120.0,
                min_cost_guard=200.0,
                action_type="PAUSE",
                action_param_pct=15.0,
                execution_mode="DRY_RUN",
                cooldown_minutes=90,
            ),
            AutomationRule(
                owner_user_id=owner_uid,
                name="优质加微低成本放量加预算",
                engine_type="ALL",
                target_scope="PROMOTION",
                metric_name="wecom_cost",
                operator="LT",
                threshold_value=180.0,
                min_cost_guard=500.0,
                action_type="INCREASE_BUDGET",
                action_param_pct=15.0,
                execution_mode="APPROVAL",
                cooldown_minutes=120,
            ),
            AutomationRule(
                owner_user_id=owner_uid,
                name="千川乘方低投产降预算保护",
                engine_type="QIANCHUAN",
                target_scope="PROJECT",
                metric_name="valid_lead_cost",
                operator="GT",
                threshold_value=150.0,
                min_cost_guard=300.0,
                action_type="DECREASE_BUDGET",
                action_param_pct=15.0,
                execution_mode="DRY_RUN",
                cooldown_minutes=90,
            ),
        ]
    )

    # 10. Operation History & Batch Build sample tasks (v0.3.0)
    db.add_all(
        [
            OperationHistory(
                owner_user_id=owner_uid,
                account_id=enabled_accts[0].id,
                source_type="BATCH_BUILDER",
                operator_name="演示管理员",
                object_type="PROMOTION",
                object_id="AD1700100199",
                action="BATCH_CREATE",
                detail_json='{"budget_yuan": 1500, "materials": ["MAT_1001", "MAT_1002"]}',
                operated_at=now - timedelta(hours=30),
            ),
            OperationHistory(
                owner_user_id=owner_uid,
                account_id=enabled_accts[1].id if len(enabled_accts) > 1 else enabled_accts[0].id,
                source_type="PLATFORM_MANUAL",
                operator_name="张敏(投手)",
                object_type="PROJECT",
                object_id="P2900200101",
                action="BUDGET_UP",
                detail_json='{"before_budget": 3000, "after_budget": 3800, "reason": "千川乘方放量"}',
                operated_at=now - timedelta(hours=12),
            ),
            OperationHistory(
                owner_user_id=owner_uid,
                account_id=enabled_accts[0].id,
                source_type="AUTOMATION_ENGINE",
                operator_name="自动化引擎",
                object_type="PROMOTION",
                object_id="AD1700100199",
                action="DRY_RUN_SUGGEST",
                detail_json='{"rule": "超成本无留资止损保护", "valid_lead_cost": 132.5}',
                operated_at=now - timedelta(hours=4),
            ),
            BatchBuildTask(
                owner_user_id=owner_uid,
                name="爆款脚本跨户放量演练",
                engine_type="AD_V3",
                mode="DRY_RUN",
                account_ids_json=f"[{enabled_accts[0].id}]",
                material_ids_json='["MAT_1001", "MAT_1002"]',
                config_json='{"daily_budget_yuan": 1200, "bid_yuan": 55}',
                quota_check_json="[]",
                planned_count=2,
                created_count=0,
                status="dry_run",
                created_at=now - timedelta(hours=18),
            ),
        ]
    )

    # 11. TokenKeepalive Policy & initial refresh audit logs (v0.5.0)
    db.add(
        TokenKeepaliveConfig(
            owner_user_id=owner_uid,
            auto_refresh_enabled=True,
            check_interval_minutes=15,
            access_refresh_ahead_minutes=120,
            refresh_token_ahead_days=7,
            max_retry_attempts=3,
            last_run_at=now - timedelta(minutes=12),
            last_run_summary="触发:startup 成功:2 失败:0 跳过:0",
        )
    )
    db.add_all(
        [
            TokenRefreshLog(
                owner_user_id=owner_uid,
                credential_id=cred_ad.id,
                credential_name=cred_ad.name,
                platform_type=cred_ad.platform_type,
                trigger_source="startup",
                action="simulated_refresh",
                rotation_version=1,
                attempts=1,
                message="初始化演示令牌并纳入 TokenKeeper 15分钟巡检保活（+24h/+30d）",
                created_at=now - timedelta(minutes=12),
            ),
            TokenRefreshLog(
                owner_user_id=owner_uid,
                credential_id=cred_qc.id,
                credential_name=cred_qc.name,
                platform_type=cred_qc.platform_type,
                trigger_source="scheduler",
                action="simulated_refresh",
                rotation_version=1,
                attempts=1,
                message="初始化千川乘方凭证令牌并纳入 TokenKeeper 自动刷新队列",
                created_at=now - timedelta(minutes=10),
            ),
        ]
    )

    db.commit()
    return {"seeded": True, "owner_uid": owner_uid, "accounts": len(enabled_accts), "leads": len(created_leads)}


if __name__ == "__main__":
    with SessionLocal() as session:
        print(seed_demo_data(session))
