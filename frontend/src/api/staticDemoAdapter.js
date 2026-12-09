import demoSnapshot from "./demoSnapshot.json";

const STORAGE_KEY = "antiy_static_demo_state_v1";

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function createInitialState() {
  const s = deepClone(demoSnapshot);
  s._loggedOut = false;
  s._customOrders = [];
  return s;
}

function loadState() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw) {
      return JSON.parse(raw);
    }
  } catch (_e) {
    // ignore storage quota errors
  }
  return createInitialState();
}

let state = loadState();

function saveState() {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch (_e) {
    // ignore
  }
}

export function resetStaticDemoState() {
  state = createInitialState();
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch (_e) {
    // ignore
  }
}

function parseBody(data) {
  if (!data) return {};
  if (typeof data === "string") {
    try {
      return JSON.parse(data);
    } catch (_e) {
      return {};
    }
  }
  return data;
}

function parseQuery(config) {
  const out = {};
  const rawUrl = config.url || "";
  const qIdx = rawUrl.indexOf("?");
  if (qIdx >= 0) {
    const sp = new URLSearchParams(rawUrl.slice(qIdx + 1));
    sp.forEach((v, k) => {
      if (out[k] !== undefined) {
        out[k] = Array.isArray(out[k]) ? [...out[k], v] : [out[k], v];
      } else {
        out[k] = v;
      }
    });
  }
  if (config.params) {
    Object.entries(config.params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") out[k] = v;
    });
  }
  return out;
}

function okResponse(config, data, status = 200) {
  return Promise.resolve({
    data: deepClone(data),
    status,
    statusText: "OK",
    headers: { "content-type": "application/json" },
    config,
  });
}

function errResponse(config, status, detail) {
  const err = new Error(detail);
  err.config = config;
  err.response = {
    status,
    statusText: "Error",
    headers: { "content-type": "application/json" },
    data: { detail },
  };
  return Promise.reject(err);
}

function maskContactJs(raw) {
  const c = String(raw || "").trim();
  if (!c) return "";
  if (c.length <= 4) return "*".repeat(c.length);
  if (c.length >= 11 && /^\d+$/.test(c)) return `${c.slice(0, 3)}****${c.slice(-4)}`;
  return `${c.slice(0, 2)}***${c.slice(-2)}`;
}

// Pure JS stored-ZIP archive builder (UTF-8 filenames + CRC32) for static GitHub Pages export-pack
const CRC_TABLE = (() => {
  const tbl = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    tbl[i] = c >>> 0;
  }
  return tbl;
})();

function crc32Bytes(bytes) {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function buildStoredZipBlob(entries) {
  const enc = new TextEncoder();
  const parts = [];
  const centrals = [];
  let offset = 0;

  entries.forEach(({ name, content }) => {
    const nameBytes = enc.encode(name);
    const dataBytes = typeof content === "string" ? enc.encode(content) : content;
    const crc = crc32Bytes(dataBytes);

    const lh = new ArrayBuffer(30);
    const lv = new DataView(lh);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true); // UTF-8
    lv.setUint16(8, 0, true); // STORE
    lv.setUint16(10, 0, true);
    lv.setUint16(12, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, dataBytes.length, true);
    lv.setUint32(22, dataBytes.length, true);
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, 0, true);

    parts.push(new Uint8Array(lh), nameBytes, dataBytes);

    const ch = new ArrayBuffer(46);
    const cv = new DataView(ch);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, 0, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, dataBytes.length, true);
    cv.setUint32(24, dataBytes.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, 0, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset, true);

    centrals.push(new Uint8Array(ch), nameBytes);
    offset += 30 + nameBytes.length + dataBytes.length;
  });

  const centralLen = centrals.reduce((acc, u) => acc + u.length, 0);
  const eocd = new ArrayBuffer(22);
  const ev = new DataView(eocd);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, centralLen, true);
  ev.setUint32(16, offset, true);
  ev.setUint16(20, 0, true);

  return new Blob([...parts, ...centrals, new Uint8Array(eocd)], { type: "application/zip" });
}

export function buildStaticCsvBlob(params = {}) {
  const dims = Array.isArray(params.dims) ? params.dims : [params.dims || "material"];
  const key = dims.includes("material") ? "material" : dims[0] || "material";
  const base = state.effect_summary_by_dim[key] || state.effect_summary_by_dim.material;
  const rows = [
    ["维度对象", "消耗(元)", "有效留资", "首次成交(元)", "首次ROI", "综合ROI", "当期ROI", "成熟ROI"].join(","),
    ...(base.items || []).map((r) =>
      [
        `"${String(r.label || "").replace(/"/g, '""')}"`,
        r.cost,
        r.valid_leads,
        r.first_amount,
        r.roi_first ?? "",
        r.roi_all ?? "",
        r.roi_cur ?? "",
        r.roi_mature ?? "",
      ].join(",")
    ),
  ];
  return new Blob(["\ufeff" + rows.join("\r\n")], { type: "text/csv;charset=utf-8" });
}

export function buildStaticMaterialsPackBlob(params = {}) {
  const board = params.board || "all";
  let items = state.materials_all.items || [];
  if (board !== "all") items = items.filter((r) => (r.boards || []).includes(board));
  const csvRows = [
    ["素材ID", "素材标题", "编导", "剪辑", "趋势", "近7日日均消耗(元)", "3秒完播", "有效留资", "潜力分", "人工标签"].join(","),
    ...items.map((r) =>
      [
        r.material_id,
        `"${String(r.title || "").replace(/"/g, '""')}"`,
        r.director || "",
        r.editor || "",
        r.trend_label || "",
        r.avg_7d_cost,
        r.play_3s_rate ?? "",
        r.valid_leads,
        r.potential_score,
        r.manual_tag || "",
      ].join(",")
    ),
  ];
  const md = [
    `# 爆款素材与标题套路打包报告 (${board})`,
    "",
    "| 套路 | 命中数 | 留资成本 | 评级 | 建议 |",
    "|---|---:|---:|---|---|",
    ...(state.materials_patterns.patterns || []).map(
      (p) => `| ${p.name} | ${p.material_count} | ${p.valid_lead_cost ?? "-"} | ${p.status} | ${p.advice} |`
    ),
  ].join("\n");

  return buildStoredZipBlob([
    { name: "hot_materials.csv", content: "\ufeff" + csvRows.join("\r\n") },
    { name: "title_patterns_summary.md", content: md },
  ]);
}

export function staticDemoAdapter(config) {
  const method = (config.method || "get").toLowerCase();
  const rawUrl = (config.url || "").split("?")[0];
  const path = rawUrl.replace(/^https?:\/\/[^/]+/, "").replace(/^\/api/, "");
  const params = parseQuery(config);
  const body = parseBody(config.data);

  // 1. Health & Selfcheck
  if (method === "get" && path === "/v1/health") {
    return okResponse(config, {
      ...state.health,
      kill_switch_enabled: Boolean(state.auto_config.kill_switch_enabled),
      demo_mode: "github_pages_sandbox",
    });
  }
  if (method === "get" && path === "/v1/system/selfcheck") {
    return okResponse(config, state.selfcheck);
  }
  if (method === "post" && path === "/v1/system/selfcheck/run") {
    return okResponse(config, state.selfcheck);
  }

  // 2. Auth
  if (method === "get" && path === "/v1/auth/session") {
    if (state._loggedOut) {
      return okResponse(config, { authenticated: false, user: null });
    }
    return okResponse(config, { authenticated: true, user: state._activeUser || state.me });
  }
  if (method === "post" && path === "/v1/auth/login") {
    const email = String(body.email || "").trim().toLowerCase();
    const pwd = String(body.password || "");
    if ((state._failedLogins || 0) >= 5) {
      return errResponse(config, 423, "登录失败次数过多，账号已锁定 15 分钟");
    }
    let matchedUser = null;
    if (email === "admin@antiy.local" && pwd === "AdminPass123") {
      matchedUser = deepClone(state.me);
    } else if (email === "viewer@antiy.local" && pwd === "ViewerPass123") {
      matchedUser = {
        ...deepClone(state.me),
        id: 2,
        email: "viewer@antiy.local",
        display_name: "受限访客",
        role: "viewer",
        perm_pages: ["overview", "effect"],
        allowed_pages: ["overview", "effect"],
      };
    } else if (email !== "admin@antiy.local" && email !== "viewer@antiy.local") {
      const customUser = (state.users.items || []).find((u) => String(u.email || "").toLowerCase() === email);
      const storedPwd = state._passwords && state._passwords[email];
      if (customUser && storedPwd && storedPwd === pwd) {
        matchedUser = {
          ...customUser,
          allowed_pages: customUser.perm_pages ?? null,
        };
      }
    }
    if (!matchedUser) {
      state._failedLogins = (state._failedLogins || 0) + 1;
      saveState();
      if (state._failedLogins >= 5) {
        return errResponse(config, 423, "登录失败次数过多，账号已锁定 15 分钟");
      }
      return errResponse(config, 401, "邮箱或密码错误，连续失败 5 次将锁定 15 分钟");
    }
    state._failedLogins = 0;
    state._loggedOut = false;
    state._activeUser = matchedUser;
    saveState();
    return okResponse(config, {
      access_token: "gh-pages-demo-access-token",
      refresh_token: "gh-pages-demo-refresh-token",
      user: matchedUser,
    });
  }
  if (method === "post" && path === "/v1/auth/logout") {
    state._loggedOut = true;
    saveState();
    return okResponse(config, { ok: true });
  }
  if (method === "get" && path === "/v1/auth/me") {
    return okResponse(config, state._activeUser || state.me);
  }
  if (method === "get" && path === "/v1/auth/users") {
    return okResponse(config, state.users);
  }
  if (method === "post" && path === "/v1/auth/users") {
    const newUser = {
      id: (state.users.items.length || 0) + 10,
      email: body.email || "user@antiy.local",
      display_name: body.display_name || "新建成员",
      role: body.role || "viewer",
      perm_pages: body.perm_pages ?? null,
      perm_accounts: body.perm_accounts ?? null,
      is_active: true,
      must_change_password: true,
    };
    state.users.items.push(newUser);
    state._passwords = state._passwords || {};
    state._passwords[String(newUser.email).toLowerCase()] = String(body.password || "");
    saveState();
    return okResponse(config, newUser);
  }
  if (method === "patch" && path.startsWith("/v1/auth/users/")) {
    const uid = Number(path.split("/").pop());
    const target = state.users.items.find((u) => u.id === uid);
    if (target) Object.assign(target, body);
    saveState();
    return okResponse(config, target || { ok: true });
  }
  if (method === "post" && path.startsWith("/v1/auth/users/") && path.endsWith("/unlock")) {
    return okResponse(config, { ok: true });
  }
  if (method === "get" && path === "/v1/auth/role-templates") {
    return okResponse(config, state.role_templates);
  }
  if (method === "get" && path === "/v1/auth/audit-logs") {
    return okResponse(config, state.audit_logs);
  }

  // 3. Reports & Pivot BI
  if (method === "get" && path === "/v1/reports/overview") {
    const d = String(params.days || "7");
    return okResponse(config, state.overview_by_days[d] || state.overview_by_days["7"]);
  }
  if (method === "get" && path === "/v1/reports/realtime") {
    return okResponse(config, state.realtime);
  }
  if (method === "get" && path === "/v1/reports/pivot") {
    const gran = params.granularity || "week";
    const rdim = params.row_dim || "account";
    const p = state.pivots[`${gran}:${rdim}:cost`] || state.pivots["week:account:cost"];
    return okResponse(config, p);
  }
  if (method === "get" && path === "/v1/reports/timeline") {
    const rdim = params.row_dim || "account";
    const t = deepClone(state.timelines[rdim] || state.timelines.account);
    if (params.object_keys) {
      const keys = Array.isArray(params.object_keys)
        ? params.object_keys
        : String(params.object_keys).split(",");
      const filtered = t.series.filter((s) => keys.includes(s.key));
      if (filtered.length) t.series = filtered.slice(0, 4);
    }
    return okResponse(config, t);
  }

  // 4. Effect ROI
  if (method === "get" && path === "/v1/effect/meta") {
    return okResponse(config, state.effect_meta);
  }
  if (method === "get" && path === "/v1/effect/weekly-trend") {
    return okResponse(config, state.effect_weekly);
  }
  if (method === "get" && path === "/v1/effect/summary") {
    const dims = Array.isArray(params.dims) ? params.dims : [params.dims || "material"];
    const baseKey = ["material", "account", "project", "engine"].find((k) => dims.includes(k)) || "material";
    const base = deepClone(state.effect_summary_by_dim[baseKey] || state.effect_summary_by_dim.material);
    let rows = base.items || [];

    const qClean = String(params.q || "").trim().toLowerCase();
    if (qClean) {
      rows = rows.filter(
        (r) =>
          String(r.label || "").toLowerCase().includes(qClean) ||
          String(r.row_key || "").toLowerCase().includes(qClean) ||
          String(r.director || "").toLowerCase().includes(qClean)
      );
    }
    const zeroOrder = params.zero_order || "all";
    if (zeroOrder === "zero") {
      rows = rows.filter((r) => r.cost > 0 && r.all_amount <= 0);
    } else if (zeroOrder === "has_order") {
      rows = rows.filter((r) => r.all_amount > 0);
    }
    const sortBy = params.sort_by || "cost";
    const desc = (params.sort_dir || "desc") !== "asc";
    rows.sort((a, b) => {
      const av = a[sortBy] ?? -1;
      const bv = b[sortBy] ?? -1;
      return desc ? bv - av : av - bv;
    });
    const page = Math.max(1, Number(params.page || 1));
    const pageSize = Math.max(1, Number(params.page_size || 12));
    const total = rows.length;
    base.items = rows.slice((page - 1) * pageSize, page * pageSize);
    base.pagination = { page, page_size: pageSize, total, items_in_page: base.items.length };
    return okResponse(config, base);
  }
  if (method === "get" && path.startsWith("/v1/effect/detail/")) {
    const rk = decodeURIComponent(path.slice("/v1/effect/detail/".length));
    if (state.effect_details[rk]) {
      return okResponse(config, state.effect_details[rk]);
    }
    const firstKey = Object.keys(state.effect_details)[0];
    const fallback = deepClone(state.effect_details[firstKey] || { daily_trend: [], recent_orders: [], recent_leads: [] });
    fallback.row_key = rk;
    return okResponse(config, fallback);
  }

  // 5. Funnel, Leads, CAPI, Webhooks & CRM
  if (method === "get" && path === "/v1/funnel/meta") {
    return okResponse(config, state.funnel_meta);
  }
  if (method === "get" && path === "/v1/funnel/summary") {
    const d = String(params.days || "14");
    return okResponse(config, state.funnel_summary_by_days[d] || state.funnel_summary_by_days["14"]);
  }
  if (method === "get" && path === "/v1/funnel/cs-ranking") {
    const d = String(params.days || "14");
    return okResponse(config, state.cs_ranking_by_days[d] || state.cs_ranking_by_days["14"]);
  }
  if (method === "get" && path === "/v1/leads") {
    let rows = state.leads.items || [];
    const q = String(params.q || "").trim().toLowerCase();
    if (q) {
      rows = rows.filter(
        (r) =>
          String(r.contact_masked || "").toLowerCase().includes(q) ||
          String(r.cs_agent_name || "").toLowerCase().includes(q) ||
          String(r.material_id || "").toLowerCase().includes(q) ||
          String(r.clue_id || "").toLowerCase().includes(q)
      );
    }
    const page = Math.max(1, Number(params.page || 1));
    const pageSize = Math.max(1, Number(params.page_size || 10));
    return okResponse(config, {
      pagination: { page, page_size: pageSize, total: rows.length },
      items: rows.slice((page - 1) * pageSize, page * pageSize),
    });
  }
  if (method === "get" && path === "/v1/capi/logs") {
    return okResponse(config, state.capi_logs);
  }
  if (method === "post" && path === "/v1/capi/dispatch") {
    const dedupKey = `1:${body.target_channel || "EVENT_MANAGER"}:${body.event_type || "consult_clue"}:${body.lead_id}`;
    const existing = (state.capi_logs.items || []).find((c) => c.dedup_key === dedupKey);
    if (existing) {
      return okResponse(config, { id: existing.id, deduplicated: true, status: existing.status, mode: existing.mode, dedup_key: dedupKey });
    }
    const logItem = {
      id: Date.now(),
      lead_id: body.lead_id,
      dedup_key: dedupKey,
      target_channel: body.target_channel || "EVENT_MANAGER",
      event_type: body.event_type || "consult_clue",
      value_yuan: body.value_yuan || 0,
      mode: body.mode || "DRY_RUN",
      status: body.mode === "LIVE" ? "success" : "dry_run",
      retry_count: 0,
      error_message: "",
      created_at: new Date().toISOString(),
      dispatched_at: new Date().toISOString(),
    };
    state.capi_logs.items.unshift(logItem);
    saveState();
    return okResponse(config, { id: logItem.id, deduplicated: false, status: logItem.status, mode: logItem.mode, dedup_key: dedupKey });
  }
  if (method === "post" && path.startsWith("/v1/webhooks/")) {
    const ch = path.includes("wecom") ? "wecom" : path.includes("cs-saas") ? "cs_saas" : "douyin_im";
    const newLead = {
      id: Date.now(),
      channel_source: ch,
      clue_id: body.clue_id || `CLUE_${Date.now()}`,
      click_id: body.click_id || "",
      advertiser_id: body.advertiser_id || "17001001",
      material_id: body.material_id || "MAT_1001",
      contact_masked: maskContactJs(body.contact || body.phone || "139****5678"),
      cs_agent_name: body.cs_agent_name || "值班顾问A",
      is_ai_handled: false,
      first_response_sec: body.first_response_sec || 18,
      session_opened: true,
      is_valid_lead: body.is_valid_lead ?? true,
      is_wecom_added: Boolean(body.is_wecom_added || ch === "wecom"),
      intention_level: "high",
      lead_date: new Date().toISOString().slice(0, 10),
    };
    state.leads.items.unshift(newLead);
    saveState();
    return okResponse(config, { accepted: true, deduplicated: false, lead_id: newLead.id });
  }
  if (method === "get" && path === "/v1/crm/reconcile") {
    return okResponse(config, state.crm_reconcile);
  }
  if (method === "post" && path === "/v1/crm/orders/import") {
    const lines = String(body.csv_text || "").trim().split(/\r?\n/).filter(Boolean);
    if (lines.length < 2) {
      return errResponse(config, 400, "CSV 至少需要表头与一行订单数据");
    }
    const headers = lines[0].split(",").map((h) => h.trim());
    const amtIdx = headers.indexOf("amount_yuan");
    const dateIdx = headers.indexOf("buy_date");
    let imported = 0;
    for (let i = 1; i < lines.length; i++) {
      const cols = lines[i].split(",");
      const amt = Number(cols[amtIdx] || 0);
      if (amt <= 0) continue;
      const ym = String(cols[dateIdx] || new Date().toISOString().slice(0, 10)).slice(0, 7);
      let bucket = state.crm_reconcile.items.find((b) => b.month === ym);
      if (!bucket) {
        bucket = {
          month: ym,
          order_count: 0,
          total_amount: 0,
          first_order_count: 0,
          renewal_order_count: 0,
          first_amount: 0,
          renewal_amount: 0,
          paid_amount: 0,
          organic_amount: 0,
          unattributed_amount: 0,
        };
        state.crm_reconcile.items.unshift(bucket);
      }
      bucket.order_count += 1;
      bucket.total_amount = Math.round((bucket.total_amount + amt) * 100) / 100;
      bucket.first_order_count += 1;
      bucket.first_amount = Math.round((bucket.first_amount + amt) * 100) / 100;
      bucket.paid_amount = Math.round((bucket.paid_amount + amt) * 100) / 100;
      imported += 1;
    }
    saveState();
    return okResponse(config, { imported_rows: imported, imported, customers_recalculated: imported });
  }

  // 6. Materials
  if (method === "get" && path === "/v1/materials/meta") {
    return okResponse(config, state.materials_meta);
  }
  if (method === "get" && path === "/v1/materials/patterns") {
    return okResponse(config, state.materials_patterns);
  }
  if (method === "get" && path === "/v1/materials/list") {
    let rows = state.materials_all.items || [];
    const board = params.board || "all";
    const q = String(params.q || "").trim().toLowerCase();
    if (q) {
      rows = rows.filter(
        (r) =>
          String(r.title || "").toLowerCase().includes(q) ||
          String(r.director || "").toLowerCase().includes(q) ||
          String(r.editor || "").toLowerCase().includes(q) ||
          String(r.material_id || "").toLowerCase().includes(q)
      );
    }
    if (board !== "all") {
      rows = rows.filter((r) => (r.boards || []).includes(board));
    }
    const page = Math.max(1, Number(params.page || 1));
    const pageSize = Math.max(1, Number(params.page_size || 10));
    return okResponse(config, {
      window: state.materials_all.window,
      board_counts: state.materials_all.board_counts,
      pagination: { page, page_size: pageSize, total: rows.length },
      items: rows.slice((page - 1) * pageSize, page * pageSize),
    });
  }
  if (method === "post" && path.startsWith("/v1/materials/") && path.endsWith("/tag")) {
    const mid = decodeURIComponent(path.slice("/v1/materials/".length, -"/tag".length));
    const item = state.materials_all.items.find((m) => m.material_id === mid);
    if (item) {
      item.manual_tag = String(body.manual_tag || "").trim();
      saveState();
    }
    return okResponse(config, { material_id: mid, manual_tag: item ? item.manual_tag : "" });
  }

  // 7. Automation, Batch Builder & History
  if (method === "get" && path === "/v1/automation/config") {
    return okResponse(config, state.auto_config);
  }
  if (method === "put" && path === "/v1/automation/config") {
    Object.assign(state.auto_config, body, { updated_at: new Date().toISOString() });
    saveState();
    return okResponse(config, state.auto_config);
  }
  if (method === "get" && path === "/v1/automation/rules") {
    return okResponse(config, state.auto_rules);
  }
  if (method === "post" && path === "/v1/automation/rules") {
    const newRule = {
      id: Date.now(),
      ...body,
      execution_mode: body.execution_mode || "DRY_RUN",
      is_enabled: true,
    };
    state.auto_rules.items.push(newRule);
    saveState();
    return okResponse(config, { id: newRule.id, name: newRule.name, execution_mode: newRule.execution_mode });
  }
  if (method === "post" && path === "/v1/automation/evaluate") {
    return okResponse(config, {
      kill_switch_enabled: state.auto_config.kill_switch_enabled,
      unhealthy_freeze: false,
      selfcheck_level: state.selfcheck.level,
      evaluated_rules: (state.auto_rules.items || []).length,
      generated_actions: 0,
      actions: [],
    });
  }
  if (method === "get" && path === "/v1/automation/logs") {
    return okResponse(config, state.auto_logs);
  }
  if (method === "post" && path.startsWith("/v1/automation/logs/")) {
    const segs = path.split("/");
    const lid = Number(segs[4]);
    const act = segs[5];
    const logObj = state.auto_logs.items.find((l) => l.id === lid);
    if (logObj) {
      logObj.status = act === "approve" ? "executed" : "rejected";
      saveState();
    }
    return okResponse(config, { id: lid, status: logObj?.status || "executed" });
  }
  if (method === "post" && path === "/v1/automation/batch/preview") {
    const acctIds = body.account_ids || [];
    const matIds = body.material_ids || [];
    if (!acctIds.length) return errResponse(config, 400, "请至少选择一个投放账户");
    if (!matIds.length) return errResponse(config, 400, "请至少选择一个已过审素材");
    const quotaChecks = acctIds.map((aid) => {
      const a = state.accounts.items.find((x) => x.id === aid) || { id: aid, internal_name: `账户${aid}`, engine_type: "AD_V3", active_quota_used: 5, active_quota_limit: 50 };
      const limit = a.active_quota_limit || 50;
      const used = a.active_quota_used || 0;
      return {
        account_id: a.id,
        account_name: a.internal_name || a.advertiser_name,
        engine_type: a.engine_type,
        used,
        limit,
        remaining: Math.max(0, limit - used),
        planned: matIds.length,
        quota_ok: used + matIds.length <= limit,
        warnings: [],
      };
    });
    return okResponse(config, {
      name: body.name || "跨户批量基建",
      engine_type: body.engine_type || "AD_V3",
      account_count: acctIds.length,
      material_count: matIds.length,
      planned_count: acctIds.length * matIds.length,
      all_quota_ok: quotaChecks.every((q) => q.quota_ok),
      kill_switch_enabled: Boolean(state.auto_config.kill_switch_enabled),
      quota_checks: quotaChecks,
    });
  }
  if (method === "post" && path === "/v1/automation/batch/execute") {
    if (body.mode === "EXECUTE" && state.auto_config.kill_switch_enabled) {
      return errResponse(config, 409, "全局急停开关（Kill Switch）已开启，禁止执行批量搭建");
    }
    const acctIds = body.account_ids || [];
    const matIds = body.material_ids || [];
    const planned = acctIds.length * matIds.length;
    const created = body.mode === "EXECUTE" ? planned : 0;
    const task = {
      id: Date.now(),
      name: body.name || "跨户批量基建",
      engine_type: body.engine_type || "AD_V3",
      mode: body.mode || "DRY_RUN",
      account_ids: acctIds,
      material_ids: matIds,
      planned_count: planned,
      created_count: created,
      status: body.mode === "EXECUTE" ? "executed" : "dry_run",
      created_at: new Date().toISOString(),
    };
    state.batch_tasks.items.unshift(task);
    state.history_list.items.unshift({
      id: Date.now() + 1,
      account_id: acctIds[0] || null,
      account_name: "在线沙盒演示户",
      source_type: "BATCH_BUILDER",
      operator_name: state.me.display_name,
      object_type: "PROMOTION",
      object_id: `batch_task:${task.id}`,
      action: body.mode === "EXECUTE" ? "BATCH_CREATE" : "BATCH_DRY_RUN",
      detail: { planned_count: planned },
      operated_at: new Date().toISOString(),
    });
    saveState();
    return okResponse(config, { task_id: task.id, ...task });
  }
  if (method === "get" && path === "/v1/automation/batch/tasks") {
    return okResponse(config, state.batch_tasks);
  }
  if (method === "get" && path === "/v1/history/list") {
    return okResponse(config, state.history_list);
  }
  if (method === "get" && path === "/v1/history/llm-config") {
    return okResponse(config, state.llm_config);
  }
  if (method === "put" && path === "/v1/history/llm-config") {
    state.llm_config = {
      configured: Boolean(body.is_active && (body.api_key || state.llm_config.has_api_key)),
      provider_name: body.provider_name || "openai-compatible",
      base_url: body.base_url || "",
      model_name: body.model_name || "gpt-4o-mini",
      is_active: Boolean(body.is_active),
      has_api_key: Boolean(body.api_key || state.llm_config.has_api_key),
      api_key_masked: body.api_key ? `${String(body.api_key).slice(0, 4)}****` : state.llm_config.api_key_masked,
    };
    saveState();
    return okResponse(config, state.llm_config);
  }
  if (method === "post" && path === "/v1/history/diagnose") {
    return okResponse(config, state.diagnose_sample);
  }

  // 8. Accounts, Projects, Apps, Sync
  if (method === "get" && path === "/v1/accounts") {
    return okResponse(config, state.accounts);
  }
  if (method === "get" && path === "/v1/accounts/team-stats") {
    return okResponse(config, state.team_stats);
  }
  if (method === "get" && path === "/v1/projects") {
    return okResponse(config, state.projects);
  }
  if (method === "post" && path === "/v1/projects") {
    const p = { id: Date.now(), name: body.name || "新项目", description: body.description || "" };
    state.projects.items.push(p);
    saveState();
    return okResponse(config, p);
  }
  if (method === "get" && path === "/v1/apps") {
    return okResponse(config, state.apps);
  }
  if (method === "post" && path === "/v1/apps") {
    const appObj = {
      id: Date.now(),
      name: body.name || "新建开放平台应用",
      platform_type: body.platform_type || "OCEAN_AD",
      app_id: body.app_id || "1800009999",
      redirect_uri: body.redirect_uri || "http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
      last_verify_status: "unverified",
    };
    state.apps.items.push(appObj);
    saveState();
    return okResponse(config, appObj);
  }
  if (method === "delete" && path.startsWith("/v1/apps/") && path.split("/").length === 4) {
    const credId = Number(path.split("/").pop());
    state.apps.items = (state.apps.items || []).filter((a) => a.id !== credId);
    state.token_status.items = (state.token_status.items || []).filter((t) => t.credential_id !== credId);
    saveState();
    return okResponse(config, { ok: true });
  }
  if (method === "get" && path === "/v1/apps/keepalive-policy") {
    if (!state.keepalive_policy) {
      state.keepalive_policy = {
        policy: {
          auto_refresh_enabled: true,
          check_interval_minutes: 15,
          access_refresh_ahead_minutes: 120,
          refresh_token_ahead_days: 7,
          max_retry_attempts: 3,
          last_run_at: new Date().toISOString(),
          last_run_summary: "在线沙盒模拟保活",
        },
        runtime: {
          bi_role: "standalone",
          can_run_token_refresh: true,
          scheduler_running: true,
          mode_label: "GitHub Pages 在线保活沙盒",
        },
        recent_logs: [],
      };
    }
    return okResponse(config, state.keepalive_policy);
  }
  if (method === "put" && path === "/v1/apps/keepalive-policy") {
    if (!state.keepalive_policy) {
      state.keepalive_policy = { policy: {}, runtime: { scheduler_running: true, mode_label: "GitHub Pages 在线保活沙盒" }, recent_logs: [] };
    }
    Object.assign(state.keepalive_policy.policy, body, { updated_at: new Date().toISOString() });
    saveState();
    return okResponse(config, state.keepalive_policy);
  }
  if (method === "post" && path === "/v1/apps/quick-connect") {
    const appIdStr = String(body.app_id || "").trim();
    const nameStr = String(body.name || "新建接入应用").trim();
    const plat = body.platform_type || "OCEAN_AD";
    const redirectUri = body.redirect_uri || "http://127.0.0.1:8002/api/v1/accounts/oauth/callback";
    let cred = (state.apps.items || []).find((a) => String(a.app_id) === appIdStr);
    if (!cred) {
      cred = {
        id: Date.now(),
        name: nameStr,
        platform_type: plat,
        app_id: appIdStr,
        redirect_uri: redirectUri,
        is_active: true,
        last_verify_status: "unverified",
        secret_configured: true,
      };
      state.apps.items.push(cred);
    } else {
      cred.name = nameStr;
      cred.platform_type = plat;
      cred.redirect_uri = redirectUri;
    }
    const baseAuth =
      plat === "QIANCHUAN"
        ? "https://qianchuan.jinritemai.com/openapi/qc/audit/oauth.html"
        : "https://open.oceanengine.com/audit/oauth.html";
    const authorizeUrl = `${baseAuth}?app_id=${encodeURIComponent(appIdStr)}&redirect_uri=${encodeURIComponent(redirectUri)}&state=demo_state_${cred.id}`;

    const rawCode = String(body.auth_code_or_url || "").trim();
    let tokenBound = false;
    let tokenResult = null;
    if (rawCode) {
      cred.last_verify_status = "ok";
      const nowIso = new Date().toISOString();
      const expIso = new Date(Date.now() + 86400 * 1000).toISOString();
      const refExpIso = new Date(Date.now() + 30 * 86400 * 1000).toISOString();
      let tok = (state.token_status.items || []).find((t) => t.credential_id === cred.id);
      if (!tok) {
        tok = {
          token_id: Date.now() + 1,
          credential_id: cred.id,
          credential_name: cred.name,
          platform_type: cred.platform_type,
          app_id: cred.app_id,
          subject_key: body.subject_key || "default",
          rotation_version: 1,
          expires_at: expIso,
          refresh_expires_at: refExpIso,
          access_remaining_seconds: 86400,
          refresh_remaining_days: 30,
          access_ttl_pct: 100,
          refresh_ttl_pct: 100,
          auto_refresh_due: false,
          status_level: "ok",
          last_refreshed_at: nowIso,
          last_refresh_error: "",
        };
        state.token_status.items.push(tok);
      } else {
        tok.rotation_version += 1;
        tok.access_remaining_seconds = 86400;
        tok.refresh_remaining_days = 30;
        tok.access_ttl_pct = 100;
        tok.refresh_ttl_pct = 100;
        tok.status_level = "ok";
        tok.last_refreshed_at = nowIso;
        tok.last_refresh_error = "";
      }
      if (state.keepalive_policy?.recent_logs) {
        state.keepalive_policy.recent_logs.unshift({
          id: Date.now() + 2,
          credential_id: cred.id,
          credential_name: cred.name,
          platform_type: cred.platform_type,
          trigger_source: "quick_connect",
          action: "exchange_simulated",
          rotation_version: tok.rotation_version,
          attempts: 1,
          message: `在线沙盒换取令牌成功（v${tok.rotation_version}，+24h/+30d）`,
          created_at: nowIso,
        });
      }
      tokenBound = true;
      tokenResult = {
        credential_id: cred.id,
        bound_advertisers: [],
        expires_at: expIso,
        refresh_expires_at: refExpIso,
        rotation_version: tok.rotation_version,
      };
    }
    saveState();
    return okResponse(config, {
      credential: cred,
      authorize_url: authorizeUrl,
      token_bound: tokenBound,
      token_result: tokenResult,
    });
  }
  if (method === "post" && path.startsWith("/v1/apps/") && path.endsWith("/verify")) {
    return okResponse(config, { ok: true, status: "ok", message: "静态演示模式：凭证格式合规（接入实时 API 需连接线上后端）" });
  }
  if (method === "get" && path.startsWith("/v1/apps/") && path.endsWith("/authorize-url")) {
    return okResponse(config, { authorize_url: "https://open.oceanengine.com/audit/oauth.html" });
  }
  if (method === "post" && path.startsWith("/v1/apps/") && path.endsWith("/bind")) {
    return okResponse(config, { bound_advertisers: [] });
  }
  if (method === "get" && path === "/v1/apps/token-status") {
    return okResponse(config, state.token_status);
  }
  if (method === "post" && path === "/v1/apps/keepalive") {
    const force = String(params.force || "") === "true";
    const targetCredId = params.credential_id ? Number(params.credential_id) : null;
    const nowIso = new Date().toISOString();
    let refreshed = 0;
    let skippedTokens = 0;
    const results = [];
    (state.token_status.items || []).forEach((tok) => {
      if (targetCredId && tok.credential_id !== targetCredId) return;
      if (force || tok.auto_refresh_due) {
        tok.rotation_version = Number(tok.rotation_version || 1) + 1;
        tok.access_remaining_seconds = 86400;
        tok.refresh_remaining_days = 30;
        tok.access_ttl_pct = 100;
        tok.refresh_ttl_pct = 100;
        tok.auto_refresh_due = false;
        tok.status_level = "ok";
        tok.last_refreshed_at = nowIso;
        tok.last_refresh_error = "";
        refreshed += 1;
        results.push({ credential_id: tok.credential_id, action: "simulated_refresh", rotation_version: tok.rotation_version });
        if (state.keepalive_policy?.recent_logs) {
          state.keepalive_policy.recent_logs.unshift({
            id: Date.now() + tok.credential_id,
            credential_id: tok.credential_id,
            credential_name: tok.credential_name,
            platform_type: tok.platform_type,
            trigger_source: "manual",
            action: "simulated_refresh",
            rotation_version: tok.rotation_version,
            attempts: 1,
            message: `沙盒轮转成功（v${tok.rotation_version}，+24h/+30d）`,
            created_at: nowIso,
          });
        }
      } else {
        skippedTokens += 1;
        results.push({ credential_id: tok.credential_id, action: "skipped" });
      }
    });
    if (state.keepalive_policy?.policy) {
      state.keepalive_policy.policy.last_run_at = nowIso;
      state.keepalive_policy.policy.last_run_summary = `触发:manual 成功:${refreshed} 失败:0 跳过:${skippedTokens}`;
    }
    saveState();
    return okResponse(config, { skipped: false, refreshed, failed: 0, skipped_tokens: skippedTokens, results });
  }
  if (method === "get" && path === "/v1/sync") {
    return okResponse(config, state.sync_tasks);
  }
  if (method === "get" && path === "/v1/sync/freshness") {
    return okResponse(config, state.sync_freshness);
  }
  if (method === "post" && path === "/v1/sync/run-now") {
    return okResponse(config, { skipped: false, status: "success", rows_written: 0 });
  }

  return errResponse(config, 404, `Static demo endpoint not mocked: ${method.toUpperCase()} ${path}`);
}
