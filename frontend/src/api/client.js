import axios from "axios";
import { staticDemoAdapter } from "./staticDemoAdapter";

const TOKEN_KEY = "antiy_access_token";
const REFRESH_KEY = "antiy_refresh_token";
const CUSTOM_API_BASE_KEY = "antiy_api_base";

export const IS_STATIC_DEMO_BUILD = import.meta.env.VITE_STATIC_DEMO === "true";

// Allow linking directly via ?api_base=https://your-backend.onrender.com
if (typeof window !== "undefined") {
  try {
    const qp = new URLSearchParams(window.location.search);
    const paramBase = qp.get("api_base");
    if (paramBase !== null) {
      const cleaned = paramBase.trim().replace(/\/+$/, "");
      if (cleaned) localStorage.setItem(CUSTOM_API_BASE_KEY, cleaned);
      else localStorage.removeItem(CUSTOM_API_BASE_KEY);
    }
  } catch (_e) {
    // ignore
  }
}

export function getCustomApiBase() {
  try {
    return (localStorage.getItem(CUSTOM_API_BASE_KEY) || "").trim().replace(/\/+$/, "");
  } catch (_e) {
    return "";
  }
}

export function setCustomApiBase(url) {
  const cleaned = String(url || "").trim().replace(/\/+$/, "");
  if (cleaned) localStorage.setItem(CUSTOM_API_BASE_KEY, cleaned);
  else localStorage.removeItem(CUSTOM_API_BASE_KEY);
}

export function isStaticDemoActive() {
  return IS_STATIC_DEMO_BUILD && !getCustomApiBase();
}

export function getApiBaseUrl() {
  const custom = getCustomApiBase();
  return custom ? `${custom}/api` : "/api";
}

export function getStoredAccessToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setStoredTokens(accessToken, refreshToken) {
  if (accessToken) localStorage.setItem(TOKEN_KEY, accessToken);
  if (refreshToken) localStorage.setItem(REFRESH_KEY, refreshToken);
}

export function clearStoredTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

// 数组参数序列化器：发 a=1&a=2 而非 a[]=1（Handbook 03 §3.1）
function serializeParams(params) {
  const sp = new URLSearchParams();
  if (!params) return "";
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null || v === "") return;
    if (Array.isArray(v)) {
      v.forEach((item) => {
        if (item !== undefined && item !== null) sp.append(k, String(item));
      });
    } else {
      sp.append(k, String(v));
    }
  });
  return sp.toString();
}

const client = axios.create({
  baseURL: getApiBaseUrl(),
  timeout: 20000,
  withCredentials: true,
  paramsSerializer: serializeParams,
});

client.interceptors.request.use((config) => {
  if (isStaticDemoActive()) {
    config.adapter = staticDemoAdapter;
  } else {
    config.baseURL = getApiBaseUrl();
  }
  const token = getStoredAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let refreshPromise = null;

client.interceptors.response.use(
  // 统一解包 response.data（Handbook 03 §3.1）
  (response) => response.data,
  async (error) => {
    const status = error?.response?.status;
    const detail = error?.response?.data?.detail || error?.message || "请求失败";
    const origReq = error?.config;

    if (status === 401 && origReq && !origReq._retry && !origReq.url?.includes("/auth/login") && !isStaticDemoActive()) {
      const refToken = localStorage.getItem(REFRESH_KEY);
      if (refToken) {
        origReq._retry = true;
        try {
          if (!refreshPromise) {
            refreshPromise = axios
              .post(`${getApiBaseUrl()}/v1/auth/refresh`, { refresh_token: refToken }, { withCredentials: true })
              .then((r) => {
                setStoredTokens(r.data.access_token, r.data.refresh_token);
                return r.data.access_token;
              })
              .finally(() => {
                refreshPromise = null;
              });
          }
          const newToken = await refreshPromise;
          origReq.headers.Authorization = `Bearer ${newToken}`;
          return client(origReq);
        } catch (_e) {
          clearStoredTokens();
        }
      }
    }

    const err = new Error(detail);
    err.status = status;
    return Promise.reject(err);
  }
);

export default client;
