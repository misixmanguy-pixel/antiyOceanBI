import React, { useState } from "react";
import { PlayCircleOutlined, PlusOutlined, StopOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, InputNumber, Modal, Select, Space, Switch, Table, Tabs, Tag, Typography, message } from "antd";
import { automationApi } from "../api/modules";

export default function Automation() {
  const [ruleModal, setRuleModal] = useState(false);
  const [snapshotLog, setSnapshotLog] = useState(null);
  const qc = useQueryClient();

  const { data: cfg } = useQuery({ queryKey: ["auto-config"], queryFn: automationApi.getConfig });
  const { data: rulesData } = useQuery({ queryKey: ["auto-rules"], queryFn: automationApi.listRules });
  const { data: logsData } = useQuery({ queryKey: ["auto-logs"], queryFn: () => automationApi.listLogs(50) });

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
                    { title: "规则名", dataIndex: "name" },
                    { title: "引擎", dataIndex: "engine_type", width: 95 },
                    { title: "条件", render: (_v, r) => `${r.metric_name} ${r.operator} ${r.threshold_value} (最低消费 ¥${r.min_cost_guard})` },
                    { title: "动作", render: (_v, r) => `${r.action_type} (${r.action_param_pct}%)` },
                    {
                      title: "执行模式",
                      dataIndex: "execution_mode",
                      width: 110,
                      render: (v) => <Tag color={v === "DRY_RUN" ? "default" : v === "APPROVAL" ? "gold" : "red"}>{v}</Tag>,
                    },
                    { title: "冷却(分)", dataIndex: "cooldown_minutes", width: 80 },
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
                  pagination={{ pageSize: 10 }}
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
