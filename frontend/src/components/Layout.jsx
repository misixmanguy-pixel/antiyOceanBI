import React from "react";
import {
  ApiOutlined,
  DashboardOutlined,
  FireOutlined,
  FunnelPlotOutlined,
  LogoutOutlined,
  RiseOutlined,
  RobotOutlined,
  StopOutlined,
  TableOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Layout as AntLayout, Menu, Space, Tag, Tooltip, Typography } from "antd";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { systemApi } from "../api/modules";
import { useAuth } from "../store/AuthContext";

const { Header, Sider, Content } = AntLayout;

export const FULL_BLEED_ROUTES = ["/bi", "/effect", "/materials", "/funnel", "/automation"];

const MENU_ITEMS = [
  { key: "/", pageKey: "overview", icon: <DashboardOutlined />, label: "总览驾驶舱" },
  { key: "/bi", pageKey: "overview", icon: <TableOutlined />, label: "多维透视报表" },
  { key: "/effect", pageKey: "effect", icon: <RiseOutlined />, label: "投放效果 ROI" },
  { key: "/funnel", pageKey: "funnel", icon: <FunnelPlotOutlined />, label: "客服留资与回传" },
  { key: "/materials", pageKey: "materials", icon: <FireOutlined />, label: "爆款与潜力素材" },
  { key: "/automation", pageKey: "automation", icon: <RobotOutlined />, label: "自动化盯盘中台" },
  { key: "/apps", pageKey: "accounts", icon: <ApiOutlined />, label: "凭证账户与同步" },
  { key: "/users", pageKey: "admin_only", icon: <TeamOutlined />, label: "成员与权限" },
];

export default function AppLayout() {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: systemApi.health,
    refetchInterval: 30000,
  });

  const { data: selfcheck } = useQuery({
    queryKey: ["selfcheck"],
    queryFn: systemApi.selfcheck,
    enabled: Boolean(user),
    refetchInterval: 60000,
  });

  const isFullBleed = FULL_BLEED_ROUTES.includes(location.pathname);

  const visibleMenuItems = MENU_ITEMS.filter((item) => {
    if (item.pageKey === "admin_only") return user?.role === "admin";
    if (!user?.allowed_pages) return true;
    return user.allowed_pages.includes(item.pageKey);
  }).map(({ key, icon, label }) => ({ key, icon, label }));

  const scColor =
    selfcheck?.level === "error" ? "red" : selfcheck?.level === "warn" ? "orange" : "green";

  return (
    <AntLayout className="app-shell">
      <Sider width={196} theme="dark" className="app-sider">
        <div style={{ padding: "14px 16px", color: "#fff", fontWeight: 700, fontSize: 15, borderBottom: "1px solid rgba(255,255,255,0.08)" }}>
          antiyOceanBI
          <div style={{ fontSize: 11, fontWeight: 400, color: "#9fb3c8", marginTop: 2 }}>
            巨量 · 千川 · 留资全链路
          </div>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[location.pathname]}
          items={visibleMenuItems}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <AntLayout className="app-main">
        <Header className="app-header">
          <Space size={8}>
            <Typography.Text strong style={{ fontSize: 14 }}>
              {MENU_ITEMS.find((m) => m.key === location.pathname)?.label || "巨量全链路 BI"}
            </Typography.Text>
            {selfcheck && (
              <Tooltip title={(selfcheck.checks || []).map((c) => `${c.label}: ${c.detail}`).join(" | ")}>
                <Tag color={scColor} className="header-selfcheck-tag">
                  {selfcheck.headline}
                </Tag>
              </Tooltip>
            )}
            {health?.kill_switch_enabled && (
              <Tag color="magenta" icon={<StopOutlined />}>
                急停已开启 (Kill Switch)
              </Tag>
            )}
          </Space>
          <Space size={12}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              v{health?.version || "0.3.0"}
            </Typography.Text>
            <Tag color={user?.role === "admin" ? "blue" : user?.role === "viewer" ? "default" : "cyan"}>
              {user?.display_name || user?.email} ({user?.role})
            </Tag>
            <Button
              size="small"
              icon={<LogoutOutlined />}
              onClick={async () => {
                await logout();
                navigate("/login");
              }}
            >
              退出
            </Button>
          </Space>
        </Header>
        <Content className={`app-content ${isFullBleed ? "full-bleed" : ""}`}>
          <Outlet />
        </Content>
      </AntLayout>
    </AntLayout>
  );
}
