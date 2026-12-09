import client, { getApiBaseUrl, getStoredAccessToken, isStaticDemoActive } from "./client";
import { buildStaticCsvBlob, buildStaticMaterialsPackBlob } from "./staticDemoAdapter";

export const authApi = {
  login: (data) => client.post("/v1/auth/login", data),
  logout: () => client.post("/v1/auth/logout"),
  session: () => client.get("/v1/auth/session"),
  me: () => client.get("/v1/auth/me"),
  changePassword: (data) => client.post("/v1/auth/change-password", data),
  listUsers: () => client.get("/v1/auth/users"),
  createUser: (data) => client.post("/v1/auth/users", data),
  updateUser: (id, data) => client.patch(`/v1/auth/users/${id}`, data),
  deleteUser: (id) => client.delete(`/v1/auth/users/${id}`),
  resetPassword: (id, new_password) => client.post(`/v1/auth/users/${id}/reset-password`, { new_password }),
  unlockUser: (id) => client.post(`/v1/auth/users/${id}/unlock`),
  listRoleTemplates: () => client.get("/v1/auth/role-templates"),
  listAuditLogs: (limit = 50) => client.get("/v1/auth/audit-logs", { params: { limit } }),
};

export const systemApi = {
  health: () => client.get("/v1/health"),
  selfcheck: () => client.get("/v1/system/selfcheck"),
  runSelfcheck: () => client.post("/v1/system/selfcheck/run"),
};

export const reportsApi = {
  overview: (params) => client.get("/v1/reports/overview", { params }),
  realtime: (params) => client.get("/v1/reports/realtime", { params }),
  pivot: (params) => client.get("/v1/reports/pivot", { params }),
  timeline: (params) => client.get("/v1/reports/timeline", { params }),
};

export const effectApi = {
  meta: () => client.get("/v1/effect/meta"),
  summary: (params) => client.get("/v1/effect/summary", { params }),
  weeklyTrend: (params) => client.get("/v1/effect/weekly-trend", { params }),
  detail: (rowKey, params) => client.get(`/v1/effect/detail/${encodeURIComponent(rowKey)}`, { params }),
  exportCsv: async (params) => {
    if (isStaticDemoActive()) {
      return buildStaticCsvBlob(params);
    }
    const sp = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)));
      else sp.append(k, String(v));
    });
    const token = getStoredAccessToken();
    const res = await fetch(`${getApiBaseUrl()}/v1/effect/export?${sp.toString()}`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error("导出失败");
    return res.blob();
  },
};

export const crmApi = {
  importOrdersCsv: (csv_text) => client.post("/v1/crm/orders/import", { csv_text }),
  reconcile: () => client.get("/v1/crm/reconcile"),
};

export const funnelApi = {
  meta: () => client.get("/v1/funnel/meta"),
  summary: (params) => client.get("/v1/funnel/summary", { params }),
  csRanking: (params) => client.get("/v1/funnel/cs-ranking", { params }),
  listLeads: (params) => client.get("/v1/leads", { params }),
  listCapiLogs: (params) => client.get("/v1/capi/logs", { params }),
  dispatchCapi: (data) => client.post("/v1/capi/dispatch", data),
  ingestDouyinIm: (payload) => client.post("/v1/webhooks/douyin-im", payload),
  ingestCsSaas: (payload) => client.post("/v1/webhooks/cs-saas", payload),
  ingestWecom: (payload) => client.post("/v1/webhooks/wecom-acquisition", payload),
};

export const materialsApi = {
  meta: () => client.get("/v1/materials/meta"),
  list: (params) => client.get("/v1/materials/list", { params }),
  patterns: (params) => client.get("/v1/materials/patterns", { params }),
  tag: (id, manual_tag) => client.post(`/v1/materials/${encodeURIComponent(id)}/tag`, { manual_tag }),
  exportPack: async (params) => {
    if (isStaticDemoActive()) {
      return buildStaticMaterialsPackBlob(params);
    }
    const sp = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      sp.append(k, String(v));
    });
    const token = getStoredAccessToken();
    const res = await fetch(`${getApiBaseUrl()}/v1/materials/export-pack?${sp.toString()}`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error("打包下载失败");
    return res.blob();
  },
};

export const automationApi = {
  getConfig: () => client.get("/v1/automation/config"),
  updateConfig: (data) => client.put("/v1/automation/config", data),
  listRules: () => client.get("/v1/automation/rules"),
  createRule: (data) => client.post("/v1/automation/rules", data),
  updateRule: (id, data) => client.patch(`/v1/automation/rules/${id}`, data),
  deleteRule: (id) => client.delete(`/v1/automation/rules/${id}`),
  evaluate: () => client.post("/v1/automation/evaluate"),
  listLogs: (limit = 50) => client.get("/v1/automation/logs", { params: { limit } }),
  approveLog: (id) => client.post(`/v1/automation/logs/${id}/approve`),
  rejectLog: (id) => client.post(`/v1/automation/logs/${id}/reject`),
  previewBatch: (data) => client.post("/v1/automation/batch/preview", data),
  executeBatch: (data) => client.post("/v1/automation/batch/execute", data),
  listBatchTasks: (limit = 30) => client.get("/v1/automation/batch/tasks", { params: { limit } }),
};

export const historyApi = {
  list: (params) => client.get("/v1/history/list", { params }),
  getLlmConfig: () => client.get("/v1/history/llm-config"),
  updateLlmConfig: (data) => client.put("/v1/history/llm-config", data),
  diagnose: (data) => client.post("/v1/history/diagnose", data),
};

export const accountsApi = {
  list: () => client.get("/v1/accounts"),
  teamStats: () => client.get("/v1/accounts/team-stats"),
  updateLabel: (id, data) => client.put(`/v1/accounts/${id}/label`, data),
  toggle: (id) => client.post(`/v1/accounts/${id}/toggle`),
  listProjects: () => client.get("/v1/projects"),
  createProject: (data) => client.post("/v1/projects", data),
  listApps: () => client.get("/v1/apps"),
  createApp: (data) => client.post("/v1/apps", data),
  deleteApp: (id) => client.delete(`/v1/apps/${id}`),
  quickConnect: (data) => client.post("/v1/apps/quick-connect", data),
  verifyApp: (id) => client.post(`/v1/apps/${id}/verify`),
  getAuthUrl: (id) => client.get(`/v1/apps/${id}/authorize-url`),
  bindApp: (id, data) => client.post(`/v1/apps/${id}/bind`, data),
  tokenStatus: () => client.get("/v1/apps/token-status"),
  getKeepalivePolicy: () => client.get("/v1/apps/keepalive-policy"),
  updateKeepalivePolicy: (data) => client.put("/v1/apps/keepalive-policy", data),
  keepalive: (force = false, credentialId = null) =>
    client.post("/v1/apps/keepalive", null, {
      params: { force, ...(credentialId ? { credential_id: credentialId } : {}) },
    }),
  listSyncTasks: () => client.get("/v1/sync"),
  syncFreshness: () => client.get("/v1/sync/freshness"),
  runSyncNow: () => client.post("/v1/sync/run-now"),
};
