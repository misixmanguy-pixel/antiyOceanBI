import React, { useState } from "react";
import { KeyOutlined, PlusOutlined, SafetyCertificateOutlined, SyncOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Typography, message } from "antd";
import { useNavigate } from "react-router-dom";
import { accountsApi } from "../api/modules";

export default function AppsAccounts() {
  const [appModal, setAppModal] = useState(false);
  const [bindCredId, setBindCredId] = useState(null);
  const [authUrl, setAuthUrl] = useState("");
  const navigate = useNavigate();
  const qc = useQueryClient();

  const { data: accts } = useQuery({ queryKey: ["accounts"], queryFn: accountsApi.list });
  const { data: apps } = useQuery({ queryKey: ["apps"], queryFn: accountsApi.listApps });
  const { data: tokStatus } = useQuery({ queryKey: ["token-status"], queryFn: accountsApi.tokenStatus });
  const { data: syncTasks } = useQuery({ queryKey: ["sync-tasks"], queryFn: accountsApi.listSyncTasks });

  const createAppMut = useMutation({
    mutationFn: accountsApi.createApp,
    onSuccess: () => {
      message.success("应用凭证已添加");
      setAppModal(false);
      qc.invalidateQueries({ queryKey: ["apps"] });
    },
    onError: (e) => message.error(e.message),
  });

  const verifyMut = useMutation({
    mutationFn: accountsApi.verifyApp,
    onSuccess: (res) => message.info(`密钥体检结果：${res.message}`),
    onError: (e) => message.error(e.message),
  });

  const bindMut = useMutation({
    mutationFn: ({ id, val }) => accountsApi.bindApp(id, { auth_code_or_url: val }),
    onSuccess: (res) => {
      message.success(`绑定成功，同步账户：${(res.bound_advertisers || []).length} 个`);
      setBindCredId(null);
      qc.invalidateQueries({ queryKey: ["token-status"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (e) => message.error(e.message),
  });

  const syncNowMut = useMutation({
    mutationFn: accountsApi.runSyncNow,
    onSuccess: () => {
      message.success("同步巡检任务已完成");
      qc.invalidateQueries({ queryKey: ["sync-tasks"] });
    },
    onError: (e) => message.error(e.message),
  });

  return (
    <div>
      <Tabs
        items={[
          {
            key: "accounts",
            label: `广告账户 (${(accts?.items || []).length})`,
            children: (
              <Table
                size="small"
                rowKey="id"
                dataSource={accts?.items || []}
                columns={[
                  { title: "Advertiser ID", dataIndex: "advertiser_id" },
                  { title: "引擎", dataIndex: "engine_type", render: (v) => <Tag color={v === "QIANCHUAN" ? "purple" : "blue"}>{v}</Tag> },
                  { title: "内部命名", dataIndex: "internal_name" },
                  { title: "负责人", dataIndex: "manager_name" },
                  { title: "所属项目", dataIndex: "project_name" },
                  { title: "余额(元)", dataIndex: "balance_yuan", render: (v) => `¥${Number(v).toLocaleString()}` },
                  { title: "在投计划配额", render: (_v, r) => `${r.active_quota_used} / ${r.active_quota_limit}` },
                  { title: "状态", dataIndex: "is_enabled", render: (v) => <Tag color={v ? "green" : "default"}>{v ? "启用" : "停用"}</Tag> },
                ]}
              />
            ),
          },
          {
            key: "apps",
            label: "开放平台凭证与 Token 状态",
            children: (
              <Space direction="vertical" style={{ width: "100%" }}>
                <Card size="small">
                  <Space wrap>
                    <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => setAppModal(true)}>
                      新增开放平台应用凭证
                    </Button>
                    <Button size="small" icon={<KeyOutlined />} onClick={() => navigate("/api-connect")}>
                      前往 API 接入与令牌保活中心
                    </Button>
                  </Space>
                </Card>
                <Table
                  size="small"
                  rowKey="id"
                  dataSource={apps?.items || []}
                  pagination={false}
                  columns={[
                    { title: "名称", dataIndex: "name" },
                    { title: "平台", dataIndex: "platform_type", render: (v) => <Tag>{v}</Tag> },
                    { title: "App ID", dataIndex: "app_id" },
                    { title: "体检状态", dataIndex: "last_verify_status", render: (v) => <Tag color={v === "ok" ? "green" : "orange"}>{v}</Tag> },
                    {
                      title: "操作",
                      render: (_v, r) => (
                        <Space size={6}>
                          <Button size="small" icon={<SafetyCertificateOutlined />} onClick={() => verifyMut.mutate(r.id)}>
                            密钥体检
                          </Button>
                          <Button
                            size="small"
                            onClick={async () => {
                              try {
                                const res = await accountsApi.getAuthUrl(r.id);
                                setAuthUrl(res.authorize_url);
                                setBindCredId(r.id);
                              } catch (err) {
                                message.error(err.message || "获取授权链接失败");
                              }
                            }}
                          >
                            授权 / 粘贴码绑定
                          </Button>
                        </Space>
                      ),
                    },
                  ]}
                />
                <Card size="small" title="Token 只读状态监控（唯一 Worker 进程负责刷新，前端绝不主动轮换）">
                  <Table
                    size="small"
                    rowKey="token_id"
                    pagination={false}
                    dataSource={tokStatus?.items || []}
                    columns={[
                      { title: "凭证名", dataIndex: "credential_name" },
                      { title: "轮换次数", dataIndex: "rotation_version" },
                      { title: "Access 剩余(秒)", dataIndex: "access_remaining_seconds" },
                      { title: "Refresh 剩余(天)", dataIndex: "refresh_remaining_days" },
                      { title: "健康灯", dataIndex: "status_level", render: (v) => <Tag color={v === "ok" ? "green" : v === "warn" ? "orange" : "red"}>{v}</Tag> },
                    ]}
                  />
                </Card>
              </Space>
            ),
          },
          {
            key: "sync",
            label: "同步任务日志",
            children: (
              <Space direction="vertical" style={{ width: "100%" }}>
                <Button size="small" icon={<SyncOutlined />} loading={syncNowMut.isPending} onClick={() => syncNowMut.mutate()}>
                  立即触发同步巡检
                </Button>
                <Table
                  size="small"
                  rowKey="id"
                  dataSource={syncTasks?.items || []}
                  columns={[
                    { title: "ID", dataIndex: "id", width: 60 },
                    { title: "类型", dataIndex: "task_type" },
                    { title: "触发源", dataIndex: "trigger_source" },
                    { title: "状态", dataIndex: "status", render: (v) => <Tag color={v === "success" ? "green" : "red"}>{v}</Tag> },
                    { title: "写入行数", dataIndex: "rows_written" },
                    { title: "耗时(ms)", dataIndex: "duration_ms" },
                    { title: "开始时间", dataIndex: "started_at" },
                  ]}
                />
              </Space>
            ),
          },
        ]}
      />

      <Modal title="新增开放平台应用凭证" open={appModal} footer={null} onCancel={() => setAppModal(false)}>
        <Form layout="vertical" initialValues={{ platform_type: "OCEAN_AD" }} onFinish={createAppMut.mutate}>
          <Form.Item name="name" label="凭证备注名称" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="platform_type" label="平台类型">
            <Select options={[{ label: "巨量营销 AD", value: "OCEAN_AD" }, { label: "巨量千川", value: "QIANCHUAN" }, { label: "抖音开放平台", value: "DOUYIN_OPEN" }]} />
          </Form.Item>
          <Form.Item name="app_id" label="App ID" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="app_secret" label="App Secret" rules={[{ required: true }]}><Input.Password /></Form.Item>
          <Form.Item name="redirect_uri" label="回调地址"><Input placeholder="https://your-domain/api/v1/accounts/oauth/callback" /></Form.Item>
          <Button type="primary" htmlType="submit" block loading={createAppMut.isPending}>保存凭证</Button>
        </Form>
      </Modal>

      <Modal title="手动授权码 / 回调地址绑定" open={Boolean(bindCredId)} footer={null} onCancel={() => setBindCredId(null)}>
        <Typography.Paragraph copyable={{ text: authUrl }} style={{ fontSize: 12, wordBreak: "break-all", background: "#f5f7fa", padding: 8 }}>
          授权链接：{authUrl}
        </Typography.Paragraph>
        <Form layout="vertical" onFinish={(v) => bindMut.mutate({ id: bindCredId, val: v.auth_code_or_url })}>
          <Form.Item name="auth_code_or_url" label="粘贴 auth_code 或完整回调 URL" rules={[{ required: true }]}>
            <Input.TextArea rows={3} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={bindMut.isPending}>换取 Token 并绑定账户</Button>
        </Form>
      </Modal>
    </div>
  );
}
