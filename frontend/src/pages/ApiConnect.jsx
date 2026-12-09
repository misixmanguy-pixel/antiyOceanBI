import React, { useEffect, useState } from "react";
import {
  ApiOutlined,
  CheckCircleOutlined,
  DeleteOutlined,
  KeyOutlined,
  LinkOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  SyncOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Progress,
  Row,
  Select,
  Space,
  Steps,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from "antd";
import { accountsApi } from "../api/modules";

const PLATFORM_OPTIONS = [
  { label: "巨量广告 Open API (AD v3.0)", value: "OCEAN_AD" },
  { label: "巨量千川 (Qianchuan)", value: "QIANCHUAN" },
  { label: "抖音开放平台 (Douyin Open)", value: "DOUYIN_OPEN" },
  { label: "飞鱼 CRM 线索接入 (Feiyu)", value: "FEIYU" },
];

const ACTION_LABEL = {
  exchanged: { text: "授权码换取", color: "green" },
  exchange_simulated: { text: "演示换取", color: "cyan" },
  refreshed: { text: "正式刷新", color: "green" },
  simulated_refresh: { text: "演示续期", color: "blue" },
  failed: { text: "刷新失败", color: "red" },
  skipped: { text: "未达阈值跳过", color: "default" },
};

function formatCountdown(seconds) {
  const s = Math.max(0, Number(seconds || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h >= 24) return `${(h / 24).toFixed(1)} 天`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

export default function ApiConnect() {
  const [connectForm] = Form.useForm();
  const [policyForm] = Form.useForm();
  const [activeTab, setActiveTab] = useState("connect");
  const [generatedAuthUrl, setGeneratedAuthUrl] = useState("");
  const [lastConnectResult, setLastConnectResult] = useState(null);
  const qc = useQueryClient();

  const defaultCallbackUri =
    typeof window !== "undefined" && window.location.origin.startsWith("http") && !window.location.host.includes("github.io")
      ? `${window.location.origin}/api/v1/accounts/oauth/callback`
      : "http://127.0.0.1:8002/api/v1/accounts/oauth/callback";

  const { data: appsData } = useQuery({ queryKey: ["apps"], queryFn: accountsApi.listApps });
  const { data: tokData } = useQuery({
    queryKey: ["token-status"],
    queryFn: accountsApi.tokenStatus,
    refetchInterval: 30000,
  });
  const { data: policyData } = useQuery({
    queryKey: ["keepalive-policy"],
    queryFn: accountsApi.getKeepalivePolicy,
    refetchInterval: 30000,
  });

  const policy = policyData?.policy;
  const runtime = policyData?.runtime;
  const logs = policyData?.recent_logs || [];
  const tokens = tokData?.items || [];
  const apps = appsData?.items || [];

  useEffect(() => {
    if (policy) {
      policyForm.setFieldsValue({
        auto_refresh_enabled: policy.auto_refresh_enabled,
        check_interval_minutes: policy.check_interval_minutes,
        access_refresh_ahead_minutes: policy.access_refresh_ahead_minutes,
        refresh_token_ahead_days: policy.refresh_token_ahead_days,
        max_retry_attempts: policy.max_retry_attempts,
      });
    }
  }, [policy, policyForm]);

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["apps"] });
    qc.invalidateQueries({ queryKey: ["token-status"] });
    qc.invalidateQueries({ queryKey: ["keepalive-policy"] });
    qc.invalidateQueries({ queryKey: ["accounts"] });
    qc.invalidateQueries({ queryKey: ["selfcheck"] });
  };

  const quickConnectMut = useMutation({
    mutationFn: accountsApi.quickConnect,
    onSuccess: (res) => {
      setGeneratedAuthUrl(res.authorize_url || "");
      setLastConnectResult(res);
      if (res.token_bound) {
        message.success("应用凭证已保存并完成授权码换取，已纳入 TokenKeeper 自动保活队列");
      } else {
        message.success("应用凭证已安全加密保存，已生成官方 OAuth 授权链接");
      }
      invalidateAll();
    },
    onError: (e) => message.error(e.message || "接入失败"),
  });

  const verifyMut = useMutation({
    mutationFn: accountsApi.verifyApp,
    onSuccess: (res) => {
      message.info(`密钥体检：${res.message}`);
      invalidateAll();
    },
    onError: (e) => message.error(e.message),
  });

  const deleteMut = useMutation({
    mutationFn: accountsApi.deleteApp,
    onSuccess: () => {
      message.success("应用凭证及关联令牌已移除");
      invalidateAll();
    },
    onError: (e) => message.error(e.message),
  });

  const savePolicyMut = useMutation({
    mutationFn: accountsApi.updateKeepalivePolicy,
    onSuccess: () => {
      message.success("TokenKeeper 防过期自动保活策略已生效");
      invalidateAll();
    },
    onError: (e) => message.error(e.message),
  });

  const keepaliveMut = useMutation({
    mutationFn: ({ force, credentialId }) => accountsApi.keepalive(force, credentialId),
    onSuccess: (res) => {
      if (res?.skipped) {
        message.warning(res.reason || "当前节点跳过刷新");
      } else {
        message.success(
          `保活执行完成：成功轮转 ${res.refreshed ?? 0} 条，跳过 ${res.skipped_tokens ?? 0} 条，失败 ${res.failed ?? 0} 条`
        );
      }
      invalidateAll();
    },
    onError: (e) => message.error(e.message),
  });

  const handleConnectSubmit = (onlySaveForUrl = false) => {
    connectForm.validateFields().then((vals) => {
      const payload = {
        ...vals,
        auth_code_or_url: onlySaveForUrl ? "" : (vals.auth_code_or_url || "").trim(),
      };
      quickConnectMut.mutate(payload);
    });
  };

  const okCount = tokens.filter((t) => t.status_level === "ok").length;
  const warnCount = tokens.filter((t) => t.status_level === "warn").length;
  const errCount = tokens.filter((t) => t.status_level === "error").length;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", overflow: "hidden", gap: 8 }}>
      <Card size="small" className="page-fixed-bar" bodyStyle={{ padding: "8px 12px" }}>
        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
          <Space size={8} wrap>
            <Tag color={runtime?.scheduler_running && policy?.auto_refresh_enabled ? "green" : "orange"} icon={<SyncOutlined spin={Boolean(runtime?.scheduler_running && policy?.auto_refresh_enabled)} />}>
              {runtime?.mode_label || "TokenKeeper 保活引擎"} · {policy?.auto_refresh_enabled ? `每 ${policy?.check_interval_minutes ?? 15} 分钟自动巡检` : "自动保活已暂停"}
            </Tag>
            <Tag color="blue">已接入凭证: {apps.length}</Tag>
            <Tag color="green">健康令牌: {okCount}</Tag>
            {warnCount > 0 && <Tag color="orange">即将刷新: {warnCount}</Tag>}
            {errCount > 0 && <Tag color="red">异常待处理: {errCount}</Tag>}
            {policy?.last_run_summary && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                最近巡检：{policy.last_run_summary}
              </Typography.Text>
            )}
          </Space>
          <Space size={8}>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={keepaliveMut.isPending}
              onClick={() => keepaliveMut.mutate({ force: false, credentialId: null })}
            >
              立即检查刷新
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<ThunderboltOutlined />}
              className="token-force-rotate-btn"
              loading={keepaliveMut.isPending}
              onClick={() => keepaliveMut.mutate({ force: true, credentialId: null })}
            >
              强制全量轮转
            </Button>
          </Space>
        </Space>
      </Card>

      <div className="page-scroll-body">
        <Tabs
          size="small"
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: "connect",
              label: (
                <span>
                  <ApiOutlined /> 一站式 API 接入
                </span>
              ),
              children: (
                <Row gutter={[12, 12]}>
                  <Col xs={24} lg={11}>
                    <Card
                      size="small"
                      title={
                        <Space size={6}>
                          <KeyOutlined />
                          <span>接入开放平台应用凭证 (App ID / Secret / Auth Code)</span>
                        </Space>
                      }
                      bodyStyle={{ padding: "12px 14px" }}
                    >
                      <Form
                        form={connectForm}
                        layout="vertical"
                        size="small"
                        className="api-connect-form"
                        initialValues={{
                          platform_type: "OCEAN_AD",
                          redirect_uri: defaultCallbackUri,
                          subject_key: "default",
                        }}
                      >
                        <Row gutter={8}>
                          <Col span={12}>
                            <Form.Item name="platform_type" label="接入平台类型" rules={[{ required: true }]}>
                              <Select options={PLATFORM_OPTIONS} />
                            </Form.Item>
                          </Col>
                          <Col span={12}>
                            <Form.Item
                              name="name"
                              label="凭证备注名称"
                              rules={[{ required: true, message: "请输入应用备注名称" }]}
                            >
                              <Input placeholder="例如：巨量广告投放主体1号" />
                            </Form.Item>
                          </Col>
                        </Row>

                        <Row gutter={8}>
                          <Col span={12}>
                            <Form.Item
                              name="app_id"
                              label="App ID"
                              rules={[{ required: true, message: "请输入开放平台 App ID" }]}
                            >
                              <Input placeholder="例如：1800001234" />
                            </Form.Item>
                          </Col>
                          <Col span={12}>
                            <Form.Item
                              name="app_secret"
                              label="App Secret"
                              rules={[{ required: true, message: "请输入 App Secret" }]}
                            >
                              <Input.Password placeholder="Fernet 加密落库，不回显明文" />
                            </Form.Item>
                          </Col>
                        </Row>

                        <Form.Item name="redirect_uri" label="OAuth 回调地址 (Redirect URI)">
                          <Input placeholder="http://127.0.0.1:8002/api/v1/accounts/oauth/callback" />
                        </Form.Item>

                        <Form.Item
                          name="auth_code_or_url"
                          label="Auth Code 或完整 OAuth 回调 URL（可选：留空则先生成官方授权链接；填 demo_auth_code_test 可本地联调）"
                        >
                          <Input.TextArea
                            rows={2}
                            placeholder="直接粘贴 auth_code 或包含 ?auth_code=xxx 的完整回调 URL"
                          />
                        </Form.Item>

                        <Space wrap>
                          <Button
                            type="primary"
                            icon={<CheckCircleOutlined />}
                            className="api-connect-submit-btn"
                            loading={quickConnectMut.isPending}
                            onClick={() => handleConnectSubmit(false)}
                          >
                            保存并立即换取令牌
                          </Button>
                          <Button
                            icon={<LinkOutlined />}
                            loading={quickConnectMut.isPending}
                            onClick={() => handleConnectSubmit(true)}
                          >
                            仅保存并生成官方授权链接
                          </Button>
                        </Space>
                      </Form>
                    </Card>
                  </Col>

                  <Col xs={24} lg={13}>
                    <Space direction="vertical" style={{ width: "100%" }} size={10}>
                      <Card size="small" title="接入流程说明（自动纳入 TokenKeeper 防过期队列）" bodyStyle={{ padding: "10px 14px" }}>
                        <Steps
                          size="small"
                          current={lastConnectResult?.token_bound ? 3 : generatedAuthUrl ? 1 : 0}
                          items={[
                            { title: "填写 App ID / Secret", description: "加密保存应用凭证" },
                            { title: "获取官方授权链接", description: "携带防串号签名 state" },
                            { title: "回填 Auth Code", description: "或自动回调换取双令牌" },
                            { title: "自动巡检保活", description: "到期前主动无感续期" },
                          ]}
                        />
                        {generatedAuthUrl && (
                          <Alert
                            style={{ marginTop: 10 }}
                            type={lastConnectResult?.token_bound ? "success" : "info"}
                            message={
                              lastConnectResult?.token_bound
                                ? `凭证 #${lastConnectResult.credential?.id} 已完成令牌绑定（v${lastConnectResult.token_result?.rotation_version || 1}），将由后台自动保活防止过期掉线`
                                : "已生成带防串号校验 state 的官方授权链接（点击下方链接去授权，或授权后把回调 URL 粘回左侧表单）"
                            }
                            description={
                              <Typography.Paragraph
                                copyable={{ text: generatedAuthUrl }}
                                style={{ marginBottom: 0, fontSize: 12, wordBreak: "break-all" }}
                              >
                                <a href={generatedAuthUrl} target="_blank" rel="noreferrer">
                                  {generatedAuthUrl}
                                </a>
                              </Typography.Paragraph>
                            }
                          />
                        )}
                      </Card>

                      <Card size="small" title={`已接入开放平台应用凭证 (${apps.length})`} bodyStyle={{ padding: "8px 12px" }}>
                        <Table
                          size="small"
                          rowKey="id"
                          pagination={false}
                          dataSource={apps}
                          columns={[
                            { title: "应用名称", dataIndex: "name" },
                            { title: "平台", dataIndex: "platform_type", render: (v) => <Tag>{v}</Tag> },
                            { title: "App ID", dataIndex: "app_id" },
                            {
                              title: "体检状态",
                              dataIndex: "last_verify_status",
                              render: (v) => <Tag color={v === "ok" ? "green" : "orange"}>{v}</Tag>,
                            },
                            {
                              title: "操作",
                              width: 240,
                              render: (_v, r) => (
                                <Space size={4}>
                                  <Button
                                    size="small"
                                    icon={<SafetyCertificateOutlined />}
                                    loading={verifyMut.isPending}
                                    onClick={() => verifyMut.mutate(r.id)}
                                  >
                                    体检
                                  </Button>
                                  <Button
                                    size="small"
                                    icon={<LinkOutlined />}
                                    onClick={async () => {
                                      try {
                                        const res = await accountsApi.getAuthUrl(r.id);
                                        setGeneratedAuthUrl(res.authorize_url);
                                        message.success("已刷新该应用的官方授权链接");
                                      } catch (err) {
                                        message.error(err.message || "获取授权链接失败");
                                      }
                                    }}
                                  >
                                    授权码URL
                                  </Button>
                                  <Popconfirm title="确定移除该凭证及其令牌吗？" onConfirm={() => deleteMut.mutate(r.id)}>
                                    <Button size="small" danger icon={<DeleteOutlined />} />
                                  </Popconfirm>
                                </Space>
                              ),
                            },
                          ]}
                        />
                      </Card>
                    </Space>
                  </Col>
                </Row>
              ),
            },
            {
              key: "policy",
              label: (
                <span>
                  <SyncOutlined /> 令牌保活策略与防过期监控
                </span>
              ),
              children: (
                <Space direction="vertical" style={{ width: "100%" }} size={10}>
                  <Card
                    size="small"
                    className="token-policy-card"
                    title="TokenKeeper 防过期防掉线策略配置（单写者锁内二次校验 + 瞬断退避重试 + 致命错误熔断）"
                    bodyStyle={{ padding: "10px 14px" }}
                  >
                    <Form
                      form={policyForm}
                      layout="inline"
                      size="small"
                      initialValues={{
                        auto_refresh_enabled: true,
                        check_interval_minutes: 15,
                        access_refresh_ahead_minutes: 120,
                        refresh_token_ahead_days: 7,
                        max_retry_attempts: 3,
                      }}
                      onFinish={(vals) => savePolicyMut.mutate(vals)}
                    >
                      <Form.Item name="auto_refresh_enabled" label="后台自动保活" valuePropName="checked">
                        <Switch checkedChildren="开启" unCheckedChildren="暂停" />
                      </Form.Item>
                      <Form.Item name="check_interval_minutes" label="巡检间隔(分)">
                        <InputNumber min={5} max={120} style={{ width: 76 }} />
                      </Form.Item>
                      <Form.Item name="access_refresh_ahead_minutes" label="Access 提前刷新(分)">
                        <InputNumber min={10} max={720} style={{ width: 82 }} />
                      </Form.Item>
                      <Form.Item name="refresh_token_ahead_days" label="Refresh 提前轮转(天)">
                        <InputNumber min={1} max={25} style={{ width: 76 }} />
                      </Form.Item>
                      <Form.Item name="max_retry_attempts" label="失败重试上限">
                        <InputNumber min={1} max={5} style={{ width: 68 }} />
                      </Form.Item>
                      <Form.Item>
                        <Button
                          type="primary"
                          htmlType="submit"
                          className="token-policy-save-btn"
                          loading={savePolicyMut.isPending}
                        >
                          保存保活策略
                        </Button>
                      </Form.Item>
                    </Form>
                  </Card>

                  <Card size="small" title={`令牌寿命监控 (${tokens.length})`} bodyStyle={{ padding: "8px 12px" }}>
                    <Table
                      size="small"
                      className="token-health-table"
                      rowKey="token_id"
                      pagination={false}
                      dataSource={tokens}
                      columns={[
                        { title: "凭证名", dataIndex: "credential_name", width: 150 },
                        { title: "平台", dataIndex: "platform_type", width: 95, render: (v) => <Tag>{v}</Tag> },
                        { title: "App ID", dataIndex: "app_id", width: 115 },
                        {
                          title: "版本",
                          dataIndex: "rotation_version",
                          width: 65,
                          render: (v) => <Tag color="purple">v{v}</Tag>,
                        },
                        {
                          title: "Access 寿命 (24h)",
                          width: 170,
                          render: (_v, r) => (
                            <Space size={6}>
                              <Progress
                                percent={r.access_ttl_pct ?? 50}
                                size="small"
                                style={{ width: 90 }}
                                showInfo={false}
                                status={r.access_remaining_seconds <= 3600 ? "exception" : "active"}
                              />
                              <span style={{ fontSize: 12 }}>{formatCountdown(r.access_remaining_seconds)}</span>
                            </Space>
                          ),
                        },
                        {
                          title: "Refresh 寿命 (30d)",
                          width: 170,
                          render: (_v, r) => (
                            <Space size={6}>
                              <Progress
                                percent={r.refresh_ttl_pct ?? 70}
                                size="small"
                                style={{ width: 90 }}
                                showInfo={false}
                                status={r.refresh_remaining_days <= 3 ? "exception" : "normal"}
                              />
                              <span style={{ fontSize: 12 }}>{r.refresh_remaining_days} 天</span>
                            </Space>
                          ),
                        },
                        {
                          title: "状态",
                          dataIndex: "status_level",
                          width: 90,
                          render: (v, r) => (
                            <Tag color={v === "ok" ? "green" : v === "warn" ? "orange" : "red"}>
                              {v === "ok" ? "正常保活" : v === "warn" ? (r.auto_refresh_due ? "待续期" : "预警") : "异常"}
                            </Tag>
                          ),
                        },
                        {
                          title: "最近报错",
                          dataIndex: "last_refresh_error",
                          ellipsis: true,
                          render: (v) => (v ? <Typography.Text type="danger" style={{ fontSize: 12 }}>{v}</Typography.Text> : "-"),
                        },
                        {
                          title: "操作",
                          width: 95,
                          render: (_v, r) => (
                            <Button
                              size="small"
                              loading={keepaliveMut.isPending}
                              onClick={() => keepaliveMut.mutate({ force: true, credentialId: r.credential_id })}
                            >
                              立即刷新
                            </Button>
                          ),
                        },
                      ]}
                    />
                  </Card>
                </Space>
              ),
            },
            {
              key: "logs",
              label: `令牌刷新审计日志 (${logs.length})`,
              children: (
                <Card size="small" bodyStyle={{ padding: "8px 12px" }}>
                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 8, size: "small" }}
                    dataSource={logs}
                    columns={[
                      { title: "时间", dataIndex: "created_at", width: 175 },
                      { title: "应用凭证", dataIndex: "credential_name", width: 140 },
                      { title: "触发源", dataIndex: "trigger_source", width: 110, render: (v) => <Tag>{v}</Tag> },
                      {
                        title: "执行动作",
                        dataIndex: "action",
                        width: 110,
                        render: (v) => {
                          const meta = ACTION_LABEL[v] || { text: v, color: "default" };
                          return <Tag color={meta.color}>{meta.text}</Tag>;
                        },
                      },
                      { title: "版本", dataIndex: "rotation_version", width: 65, render: (v) => `v${v}` },
                      { title: "尝试", dataIndex: "attempts", width: 60 },
                      { title: "详情说明", dataIndex: "message", ellipsis: true },
                    ]}
                  />
                </Card>
              ),
            },
          ]}
        />
      </div>
    </div>
  );
}
