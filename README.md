# 巨量引擎 & 巨量千川全链路 BI 与自动化投放系统（antiyOceanBI）

> 对标团队沉淀的 BI 工程体系与 [参考工程规范手册](./docs/reference-xhs-handbook/00-总控导读.md) 打造的新一代抖音/巨量全链路商业智能（BI）、自动化投放调控与客服留资转化归因平台。
>
> **当前阶段**：`v0.5.0` — 全链路 BI、自动化盯盘中台、**「API 接入与令牌中心」一站式接入 + TokenKeeper 防过期自动刷新保活**、本地单端口部署，以及 **GitHub Pages 在线应用发布 (`https://misixmanguy-pixel.github.io/antiyOceanBI/`)** 与 **Render / GHCR 容器一键云部署**就绪。
> **仓库权限提醒**：若使用 GitHub 免费账号启用 GitHub Pages，需在仓库 Settings 中开启 Pages；若使用 Private 仓库且未开通 GitHub Pro Pages，推荐直接通过根部 `render.yaml` 部署全栈镜像或在本地/云主机运行 `docker compose up -d`。

---

## 1. 系统定位与核心能力

相比小红书聚光纯读数 BI，本项目围绕抖音/巨量生态实现四大跃升：

1. **双引擎广告数据底座**：打通 **巨量营销（AD 升级版 / 智擎版 Marketing API v3.0）** 与 **巨量千川（标准 / 全域推广 / 千川・乘方 3.0）** 多主体、多凭证 OAuth 与报表同步。
2. **全链路客服留资与四口径 ROI 归因**：打通「青鸟线索通 / 飞鱼 CRM + 抖音私信（合规 AI 客服或企业号 Webhook）+ 企微获客助手 + 后端成交表（钉钉/飞书/抖店/自有 CRM）」，继承并升级「首次 / 综合 / 当期 / 成熟」四口径 ROI 与勾稽闭环。
3. **转化回传引擎（CAPI）反向喂养算法**：把后端真实「有效留资 / 加微 / 高意向 / 付费成交」自动归因回传给巨量事件管理与飞鱼，形成「投流 → 客服 → 成交 → 回传提效」闭环。
4. **安全可控的自动化投放中台**：覆盖「自动盯盘规则引擎（Dry-Run / 熔断 / 止损 / 调预算 / 调 ROI / 起量调控 / 低效卡审素材清理）」与「策略模板跨账户批量基建」。

---

## 2. 目录结构

```text
antiyOceanBI/
├── .agent/
│   └── memory/                   # Agent 长期记忆与每日只追加日报（入库跨机协作）
│       ├── MEMORY.md             # 核心铁律速查（精简版，指向具体文档）
│       └── 2026-12-08.md         # 立项调研与开发日报
├── backend/                      # FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL/SQLite + Worker
├── frontend/                     # React 18 + Vite 5 + Ant Design 5 + TanStack Query
├── ops/                          # preflight.py 十三项/全链路验收闸门 + checks/ 专项回归脚本
├── docs/
│   ├── research/                 # 市场调研、架构设计与 28 项探针清单
│   └── reference-xhs-handbook/   # 小红书 BI v1.9.26 15 份权威参考手册归档
├── docker-compose.yml            # PostgreSQL 16 + Redis 7 + API + Worker 一键编排
├── scratch/                      # 临时探针、草稿与实验脚本（随仓管理，严禁存放密钥或真实客户 PII）
├── .gitattributes                # 全仓强制 LF（.bat/.cmd 除外）
└── .gitignore                    # 严格排除 .env*、*.db、运行期日志与构建产物
```

---

## 3. 文档导航

| 文档 | 内容摘要 |
|---|---|
| [01-市场方案调研报告.md](./docs/research/01-市场方案调研报告.md) | 官方原生能力（AD 升级版/智擎版、千川乘方/全域、飞鱼/CAPI）、第三方投放 SaaS（创量/千管家/搞量/XMP/AdsDesk/有米有数）、客服留资方案（美洽/来鼓/螳螂/企微获客/自研）横评与推荐混合路线 |
| [02-巨量千川BI与自动化投放全链路方案.md](./docs/research/02-巨量千川BI与自动化投放全链路方案.md) | 端到端业务与技术架构、对标小红书 BI「十大铁律继承 + 六大技术债根治」、统一数据模型与指标口径、前端页面规划、自动化投放五大安全红线、8 周分阶段路线图 |
| [03-接口探针清单与立项待确认事项.md](./docs/research/03-接口探针清单与立项待确认事项.md) | 6 项立项前待老板拍板的关键决策 + Phase 1 动工前必测的 28 项官方接口探针清单 |
| [docs/reference-xhs-handbook/](./docs/reference-xhs-handbook/00-总控导读.md) | 小红书 BI 团队沉淀的 15 份全流程工程指南 |
| [.agent/memory/MEMORY.md](./.agent/memory/MEMORY.md) | Agent 核心铁律与自动化投放安全红线速查 |

---

## 4. 临时文件与安全约定

- 所有开发文档、临时探针脚本均通过本仓库纳入版本管理（临时脚本放 `scratch/`，Phase 1 验收通过的探针收编进 `backend/probes/`）。
- **严禁提交**：任何真实 `App Secret`、`Access Token`、`Refresh Token`、管理员密码、数据库连接串、真实客户手机号/微信号或 `.db` 数据库文件。
