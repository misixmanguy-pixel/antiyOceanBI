import React, { useState } from "react";
import { PlayCircleOutlined, PlusOutlined, RobotOutlined, SettingOutlined, StopOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  Modal,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from "antd";
import { accountsApi, automationApi, historyApi, materialsApi } from "../api/modules";

export default function Automation() {
  const [ruleModal, setRuleModal] = useState(false);
  const [snapshotLog, setSnapshotLog] = useState(null);
  const [llmModal, setLlmModal] = useState(false);
  const [batchName, setBatchName] = useState("爆款跨户扩量基建");
  const [batchEngine, setBatchEngine] = useState("AD_V3");
  const [batchAccounts, setBatchAccounts] = useState([]);
  const [batchMaterials, setBatchMaterials] = useState([]);
  const [batchBudget, setBatchBudget] = useState(1200);
  const [batchBid, setBatchBid] = useState(55);
  const [batchPreview, setBatchPreview] = useState(null);
  const [diagQuestion, setDiagQuestion] = useState("");
  const [diagResult, setDiagResult] = useState(null);
  const qc = useQueryClient();

  const { data: cfg } = useQuery({ queryKey: ["auto-config"], queryFn: automationApi.getConfig });
  const { data: rulesData } = useQuery({ queryKey: ["auto-rules"], queryFn: automationApi.listRules });
  const { data: logsData } = useQuery({ queryKey: ["auto-logs"], queryFn: () => automationApi.listLogs(50) });
  const { data: batchTasks } = useQuery({ queryKey: ["batch-tasks"], queryFn: () => automationApi.listBatchTasks(20) });
  const { data: acctsData } = useQuery({ queryKey: ["accounts-for-batch"], queryFn: accountsApi.list });
  const { data: matsData } = useQuery({
    queryKey: ["materials-for-batch"],
    queryFn: () => materialsApi.list({ board: "all", days: 14, page: 1, page_size: 40 }),
  });
  const { data: histData } = useQuery({ queryKey: ["history-list"], queryFn: () => historyApi.list({ days: 30, limit: 50 }) });
  const { data: llmCfg } = useQuery({ queryKey: ["llm-config"], queryFn: historyApi.getLlmConfig });

  const cfgMut = useMutation({
    mutationFn: (body) => automationApi.updateConfig(body),
    onSuccess: () => {
      message.success("安全开关已更新");
      qc.invalidateQueries({ queryKey: ["auto-config"] });
      qc.invalidateQueries({ queryKey: ["health"] });
    },
    onError: (e) => message.error(e.message),
  });

  const createRuleMut = useMutation({
    mutationFn: (body) => automationApi.createRule(body),
    onSuccess: () => {
      message.success("规则已创建（默认 DRY_RUN 安全模式）");
      setRuleModal(false);
      qc.invalidateQueries({ queryKey: ["auto-rules"] });
    },
    onError: (e) => message.error(e.message),
  });

  const evalMut = useMutation({
    mutationFn: automationApi.evaluate,
    onSuccess: (res) => {
      message.success(`评估 ${res.evaluated_rules} 条规则，产生 ${res.generated_actions} 条记录`);
      qc.invalidateQueries({ queryKey: ["auto-logs"] });
    },
    onError: (e) => message.error(e.message),
  });

  const decideMut = useMutation({
    mutationFn: ({ id, approve }) => (approve ? automationApi.approveLog(id) : automationApi.rejectLog(id)),
    onSuccess: () => {
      message.success("审批状态已更新");
      qc.invalidateQueries({ queryKey: ["auto-logs"] });
    },
    onError: (e) => message.error(e.message),
  });

  const previewBatchMut = useMutation({
    mutationFn: () =>
      automationApi.previewBatch({
        name: batchName,
        engine_type: batchEngine,
        account_ids: batchAccounts,
        material_ids: batchMaterials,
        daily_budget_yuan: batchBudget,
        bid_yuan: batchBid,
      }),
    onSuccess: (res) => {
      setBatchPreview(res);
      message.success(`配额预检完成：拟建 ${res.planned_count} 个计划`);
    },
    onError: (e) => message.error(e.message),
  });

  const execBatchMut = useMutation({
    mutationFn: (mode) =>
      automationApi.executeBatch({
        name: batchName,
        engine_type: batchEngine,
        mode,
        account_ids: batchAccounts,
        material_ids: batchMaterials,
        daily_budget_yuan: batchBudget,
        bid_yuan: batchBid,
      }),
    onSuccess: (res) => {
      message.success(res.mode === "EXECUTE" ? `批量基建已创建 ${res.created_count} 个计划` : `DRY_RUN 演练记录已生成 (#${res.task_id})`);
      qc.invalidateQueries({ queryKey: ["batch-tasks"] });
      qc.invalidateQueries({ queryKey: ["history-list"] });
    },
    onError: (e) => message.error(e.message),
  });

  const llmSaveMut = useMutation({
    mutationFn: historyApi.updateLlmConfig,
    onSuccess: () => {
      message.success("AI 模型配置已加密保存");
      setLlmModal(false);
      qc.invalidateQueries({ queryKey: ["llm-config"] });
    },
    onError: (e) => message.error(e.message),
  });

  const diagnoseMut = useMutation({
    mutationFn: () => historyApi.diagnose({ days: 14, question: diagQuestion }),
    onSuccess: (res) => {
      setDiagResult(res);
      message.success(`诊断完成 (${res.mode})`);
    },
    onError: (e) => message.error(e.message),
  });

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 8, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "8px 12px" } }}>
        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
          <Space>
            <StopOutlined style={{ color: cfg?.kill_switch_enabled ? "#cf1322" : "#52c41a" }} />
            <Typography.Text strong>全局自动化急停 (Kill Switch)：</Typography.Text>
            <Switch
              className="automation-kill-switch"
              checked={Boolean(cfg?.kill_switch_enabled)}
              checkedChildren="已急停"
              unCheckedChildren="运行中"
              onChange={(checked) => cfgMut.mutate({ kill_switch_enabled: checked })}
            />
            <Tag color="blue">自检异常自动冻结止损: {cfg?.freeze_on_selfcheck_unhealthy ? "开" : "关"}</Tag>
            <Tag>日操作上限: {cfg?.max_daily_ops_per_account ?? 30}次/户</Tag>
          </Space>
          <Space>
            <Button size="small" icon={<PlusOutlined />} onClick={() => setRuleModal(true)}>
              新建盯盘规则
            </Button>
            <Button size="small" type="primary" icon={<PlayCircleOutlined />} loading={evalMut.isPending} onClick={() => evalMut.mutate()}>
              立即巡检评估
            </Button>
          </Space>
        </Space>
      </Card>

      <Alert
        className="page-fixed-bar"
        type="warning"
        style={{ padding: "4px 10px" }}
        message="安全红线：新建规则强制默认 DRY_RUN；自检滞后/凭证异常时自动冻结 PAUSE 与降预算规则；每次写入保存前后双快照。"
      />

      <div className="page-scroll-body">
        <Tabs
          size="small"
          items={[
            {
              key: "rules",
              label: `盯盘规则 (${(rulesData?.items || []).length})`,
              children: (
                <Table
                  size="small"
                  rowKey="id"
                  pagination={false}
                  dataSource={rulesData?.items || []}
                  columns={[
                    { title: "规则名称", dataIndex: "name", width: 200 },
                    { title: "引擎", dataIndex: "engine_type", width: 95, render: (v) => <Tag>{v}</Tag> },
                    { title: "条件", render: (_v, r) => `${r.metric_name} ${r.operator} ${r.threshold_value} (最低耗 ¥${r.min_cost_guard})` },
                    { title: "动作", dataIndex: "action_type", width: 130 },
                    {
                      title: "执行模式",
                      dataIndex: "execution_mode",
                      width: 110,
                      render: (v) => <Tag color={v === "DRY_RUN" ? "default" : v === "APPROVAL" ? "gold" : "red"}>{v}</Tag>,
                    },
                    { title: "冷却(分)", dataIndex: "cooldown_minutes", width: 85 },
                  ]}
                />
              ),
            },
            {
              key: "logs",
              label: `执行与双快照审计 (${(logsData?.items || []).length})`,
              children: (
                <Table
                  size="small"
                  rowKey="id"
                  pagination={{ pageSize: 8 }}
                  dataSource={logsData?.items || []}
                  columns={[
                    { title: "对象", dataIndex: "target_object_name", width: 180 },
                    { title: "动作", dataIndex: "action_type", width: 120 },
                    { title: "模式", dataIndex: "mode", width: 95 },
                    {
                      title: "结果状态",
                      dataIndex: "status",
                      width: 135,
                      render: (v) => (
                        <Tag color={v === "executed" ? "green" : v.startsWith("blocked") ? "red" : v === "pending_approval" ? "gold" : "default"}>
                          {v}
                        </Tag>
                      ),
                    },
                    {
                      title: "操作/快照",
                      render: (_v, r) => (
                        <Space size={4}>
                          <Button size="small" onClick={() => setSnapshotLog(r)}>查看双快照</Button>
                          {r.status === "pending_approval" && (
                            <>
                              <Button size="small" type="primary" onClick={() => decideMut.mutate({ id: r.id, approve: true })}>批准</Button>
                              <Button size="small" danger onClick={() => decideMut.mutate({ id: r.id, approve: false })}>驳回</Button>
                            </>
                          )}
                        </Space>
                      ),
                    },
                  ]}
                />
              ),
            },
            {
              key: "batch",
              label: "跨户批量基建",
              children: (
                <Space direction="vertical" style={{ width: "100%" }} size={8}>
                  <Card size="small" styles={{ body: { padding: "8px 12px" } }}>
                    <Row gutter={[8, 8]} align="middle">
                      <Col span={6}>
                        <Input size="small" addonBefore="任务" value={batchName} onChange={(e) => setBatchName(e.target.value)} />
                      </Col>
                      <Col span={4}>
                        <Select
                          size="small"
                          style={{ width: "100%" }}
                          value={batchEngine}
                          onChange={setBatchEngine}
                          options={[{ label: "巨量 AD", value: "AD_V3" }, { label: "巨量千川", value: "QIANCHUAN" }]}
                        />
                      </Col>
                      <Col span={7}>
                        <Select
                          mode="multiple"
                          size="small"
                          maxTagCount={1}
                          style={{ width: "100%" }}
                          placeholder="选择目标投放账户"
                          value={batchAccounts}
                          onChange={setBatchAccounts}
                          options={(acctsData?.items || []).filter((a) => a.is_enabled).map((a) => ({ label: a.internal_name || a.advertiser_name, value: a.id }))}
                        />
                      </Col>
                      <Col span={7}>
                        <Select
                          mode="multiple"
                          size="small"
                          maxTagCount={1}
                          style={{ width: "100%" }}
                          placeholder="选择复用素材 (跨户)"
                          value={batchMaterials}
                          onChange={setBatchMaterials}
                          options={(matsData?.items || []).map((m) => ({ label: `${m.material_id} ${m.title.slice(0, 14)}`, value: m.material_id }))}
                        />
                      </Col>
                      <Col span={6}>
                        <InputNumber size="small" style={{ width: "100%" }} addonBefore="日预算" min={100} value={batchBudget} onChange={setBatchBudget} />
                      </Col>
                      <Col span={6}>
                        <InputNumber size="small" style={{ width: "100%" }} addonBefore="出价" min={1} value={batchBid} onChange={setBatchBid} />
                      </Col>
                      <Col span={12}>
                        <Space>
                          <Button size="small" loading={previewBatchMut.isPending} onClick={() => previewBatchMut.mutate()}>
                            1. 配额预检
                          </Button>
                          <Button size="small" loading={execBatchMut.isPending} onClick={() => execBatchMut.mutate("DRY_RUN")}>
                            2. 演练(DRY_RUN)
                          </Button>
                          <Button size="small" type="primary" danger loading={execBatchMut.isPending} onClick={() => execBatchMut.mutate("EXECUTE")}>
                            3. 执行基建
                          </Button>
                        </Space>
                      </Col>
                    </Row>
                    {batchPreview && (
                      <div style={{ marginTop: 8 }}>
                        <Space wrap>
                          <Tag color="blue">拟建总计划: {batchPreview.planned_count}</Tag>
                          <Tag color={batchPreview.all_quota_ok ? "green" : "red"}>
                            {batchPreview.all_quota_ok ? "所有账户在投配额充足" : "存在配额不足"}
                          </Tag>
                          {(batchPreview.quota_checks || []).map((qcItem) => (
                            <Tag key={qcItem.account_id} color={qcItem.quota_ok ? "default" : "red"}>
                              {qcItem.account_name}: 已用{qcItem.used}/{qcItem.limit} (余{qcItem.remaining})
                            </Tag>
                          ))}
                        </Space>
                      </div>
                    )}
                  </Card>
                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 5 }}
                    dataSource={batchTasks?.items || []}
                    columns={[
                      { title: "任务名称", dataIndex: "name" },
                      { title: "引擎", dataIndex: "engine_type", width: 95 },
                      { title: "模式", dataIndex: "mode", width: 95 },
                      { title: "拟建/实建", render: (_v, r) => `${r.planned_count} / ${r.created_count}`, width: 100 },
                      { title: "状态", dataIndex: "status", width: 95, render: (v) => <Tag color={v === "executed" ? "green" : "blue"}>{v}</Tag> },
                      { title: "时间", dataIndex: "created_at", width: 170 },
                    ]}
                  />
                </Space>
              ),
            },
            {
              key: "history",
              label: "操作时间线与 AI 诊断",
              children: (
                <Space direction="vertical" style={{ width: "100%" }} size={8}>
                  <Card size="small" styles={{ body: { padding: "8px 12px" } }}>
                    <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                      <Space>
                        <Input
                          size="small"
                          style={{ width: 280 }}
                          placeholder="输入诊断问题（如：为何昨消耗波动？）"
                          value={diagQuestion}
                          onChange={(e) => setDiagQuestion(e.target.value)}
                        />
                        <Button size="small" type="primary" icon={<ThunderboltOutlined />} loading={diagnoseMut.isPending} onClick={() => diagnoseMut.mutate()}>
                          AI 归因诊断
                        </Button>
                        <Button size="small" icon={<SettingOutlined />} onClick={() => setLlmModal(true)}>
                          LLM 配置 ({llmCfg?.configured ? llmCfg.model_name : "规则兜底"})
                        </Button>
                      </Space>
                    </Space>
                    {diagResult && (
                      <Alert
                        style={{ marginTop: 8, padding: "6px 10px" }}
                        type="info"
                        message={<span><b>[{diagResult.mode}]</b> {diagResult.summary}</span>}
                        description={(diagResult.recommendations || []).join(" · ")}
                      />
                    )}
                  </Card>
                  <Table
                    size="small"
                    rowKey="id"
                    pagination={{ pageSize: 6 }}
                    dataSource={histData?.items || []}
                    columns={[
                      { title: "时间", dataIndex: "operated_at", width: 170 },
                      { title: "来源", dataIndex: "source_type", width: 145, render: (v) => <Tag>{v}</Tag> },
                      { title: "账户", dataIndex: "account_name", width: 130 },
                      { title: "操作人", dataIndex: "operator_name", width: 110 },
                      { title: "动作", dataIndex: "action", width: 120 },
                      { title: "对象", dataIndex: "object_id", width: 130 },
                    ]}
                  />
                </Space>
              ),
            },
          ]}
        />
      </div>

      <Modal title="新建自动化盯盘规则（默认 DRY_RUN）" open={ruleModal} footer={null} onCancel={() => setRuleModal(false)}>
        <Form layout="vertical" initialValues={{ engine_type: "ALL", metric_name: "valid_lead_cost", operator: "GT", threshold_value: 120, min_cost_guard: 200, action_type: "PAUSE", execution_mode: "DRY_RUN" }} onFinish={createRuleMut.mutate}>
          <Form.Item name="name" label="规则名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="engine_type" label="引擎范围">
            <Select options={[{ label: "全部", value: "ALL" }, { label: "巨量 AD", value: "AD_V3" }, { label: "巨量千川", value: "QIANCHUAN" }]} />
          </Form.Item>
          <Form.Item name="metric_name" label="判定指标">
            <Select options={[{ label: "有效留资成本", value: "valid_lead_cost" }, { label: "无留资纯消耗", value: "cost_no_valid_lead" }, { label: "加微成本", value: "wecom_cost" }]} />
          </Form.Item>
          <Space>
            <Form.Item name="operator" label="比较">
              <Select style={{ width: 90 }} options={[{ label: ">", value: "GT" }, { label: "<", value: "LT" }]} />
            </Form.Item>
            <Form.Item name="threshold_value" label="阈值(元)" rules={[{ required: true }]}>
              <InputNumber />
            </Form.Item>
            <Form.Item name="min_cost_guard" label="起判消费门槛">
              <InputNumber />
            </Form.Item>
          </Space>
          <Form.Item name="action_type" label="触发动作">
            <Select options={[{ label: "暂停计划", value: "PAUSE" }, { label: "加预算(+15%)", value: "INCREASE_BUDGET" }, { label: "降预算(-15%)", value: "DECREASE_BUDGET" }]} />
          </Form.Item>
          <Form.Item name="execution_mode" label="执行模式">
            <Select options={[{ label: "DRY_RUN (仅记录建议，推荐)", value: "DRY_RUN" }, { label: "APPROVAL (人工审批)", value: "APPROVAL" }, { label: "AUTO (自动执行)", value: "AUTO" }]} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={createRuleMut.isPending}>创建规则</Button>
        </Form>
      </Modal>

      <Modal title="配置 AI 诊断模型 (密钥加密落库，不回传明文)" open={llmModal} footer={null} onCancel={() => setLlmModal(false)}>
        <Form
          layout="vertical"
          initialValues={{
            provider_name: llmCfg?.provider_name || "openai-compatible",
            base_url: llmCfg?.base_url || "",
            model_name: llmCfg?.model_name || "gpt-4o-mini",
            is_active: llmCfg?.is_active ?? true,
          }}
          onFinish={llmSaveMut.mutate}
        >
          <Form.Item name="provider_name" label="服务商">
            <Input />
          </Form.Item>
          <Form.Item name="base_url" label="OpenAI 兼容 Base URL">
            <Input placeholder="https://api.openai.com/v1" />
          </Form.Item>
          <Form.Item name="model_name" label="模型名称">
            <Input />
          </Form.Item>
          <Form.Item name="api_key" label={`API Key (当前: ${llmCfg?.api_key_masked || "未配置"})`}>
            <Input.Password placeholder="留空表示不修改既有密钥" />
          </Form.Item>
          <Form.Item name="is_active" label="启用在线 LLM (关闭则使用确定性规则引擎)" valuePropName="checked">
            <Switch />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={llmSaveMut.isPending} icon={<RobotOutlined />}>
            保存配置
          </Button>
        </Form>
      </Modal>

      <Modal title="写操作双快照与触发依据" open={Boolean(snapshotLog)} footer={null} onCancel={() => setSnapshotLog(null)} width={600}>
        {snapshotLog && (
          <pre style={{ background: "#f5f7fa", padding: 12, borderRadius: 6, overflow: "auto", maxHeight: 380 }}>
            {JSON.stringify(
              {
                status: snapshotLog.status,
                before_snapshot: snapshotLog.before_snapshot,
                after_snapshot: snapshotLog.after_snapshot,
                reason: snapshotLog.reason,
              },
              null,
              2
            )}
          </pre>
        )}
      </Modal>
    </div>
  );
}
