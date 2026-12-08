import React, { useState } from "react";
import { CloudUploadOutlined, SendOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Col, Input, Modal, Row, Segmented, Select, Space, Table, Tabs, Tag, Typography, message } from "antd";
import { crmApi, funnelApi } from "../api/modules";

const SAMPLE_CSV = `external_order_id,customer_id,amount_yuan,buy_date,lead_date,material_id,contact
ORD_DEMO_1,CUST_DEMO_1,1980,${new Date().toISOString().slice(0, 10)},${new Date().toISOString().slice(0, 10)},MAT_1001,13800138000`;

export default function Funnel() {
  const [days, setDays] = useState(14);
  const [leadQ, setLeadQ] = useState("");
  const [leadPage, setLeadPage] = useState(1);
  const [webhookModal, setWebhookModal] = useState(false);
  const [webhookChannel, setWebhookChannel] = useState("douyin_im");
  const [webhookContact, setWebhookContact] = useState("13912345678");
  const [webhookMaterial, setWebhookMaterial] = useState("MAT_1001");
  const [webhookAgent, setWebhookAgent] = useState("值班顾问A");
  const [csvModal, setCsvModal] = useState(false);
  const [csvText, setCsvText] = useState(SAMPLE_CSV);
  const qc = useQueryClient();

  const { data: funnel } = useQuery({
    queryKey: ["funnel-summary", days],
    queryFn: () => funnelApi.summary({ days }),
  });

  const { data: csRank } = useQuery({
    queryKey: ["cs-ranking", days],
    queryFn: () => funnelApi.csRanking({ days }),
  });

  const { data: leadsData, isFetching: leadsLoading } = useQuery({
    queryKey: ["leads-list", leadQ, leadPage],
    queryFn: () => funnelApi.listLeads({ q: leadQ, page: leadPage, page_size: 10 }),
  });

  const { data: capiLogs } = useQuery({
    queryKey: ["capi-logs"],
    queryFn: () => funnelApi.listCapiLogs({ page: 1, page_size: 15 }),
  });

  const { data: reconcileData } = useQuery({
    queryKey: ["crm-reconcile"],
    queryFn: crmApi.reconcile,
  });

  const dispatchMut = useMutation({
    mutationFn: (leadId) =>
      funnelApi.dispatchCapi({ lead_id: leadId, event_type: "consult_clue", target_channel: "EVENT_MANAGER", mode: "DRY_RUN" }),
    onSuccess: (res) => {
      message.success(res.deduplicated ? `已幂等去重 (${res.status})` : `CAPI 模拟回传完成 (${res.status})`);
      qc.invalidateQueries({ queryKey: ["capi-logs"] });
    },
    onError: (e) => message.error(e.message),
  });

  const webhookMut = useMutation({
    mutationFn: () => {
      const payload = {
        external_lead_id: `TEST_${Date.now()}`,
        clue_id: `CLUE_${Date.now()}`,
        click_id: `CLK_${Date.now()}`,
        advertiser_id: "17001001",
        material_id: webhookMaterial,
        contact: webhookContact,
        cs_agent_id: "cs_test_01",
        cs_agent_name: webhookAgent,
        first_response_sec: 18,
        is_valid_lead: true,
        is_wecom_added: webhookChannel === "wecom",
      };
      if (webhookChannel === "wecom") return funnelApi.ingestWecom(payload);
      if (webhookChannel === "cs_saas") return funnelApi.ingestCsSaas(payload);
      return funnelApi.ingestDouyinIm(payload);
    },
    onSuccess: () => {
      message.success("Webhook 线索已写入统一归因池");
      setWebhookModal(false);
      qc.invalidateQueries({ queryKey: ["leads-list"] });
      qc.invalidateQueries({ queryKey: ["funnel-summary"] });
    },
    onError: (e) => message.error(e.message),
  });

  const csvMut = useMutation({
    mutationFn: () => crmApi.importOrdersCsv(csvText),
    onSuccess: (res) => {
      message.success(`成功导入 ${res.imported_rows ?? res.imported} 笔订单，触发首次ROI缓存刷新`);
      setCsvModal(false);
      qc.invalidateQueries({ queryKey: ["crm-reconcile"] });
      qc.invalidateQueries({ queryKey: ["funnel-summary"] });
      qc.invalidateQueries({ queryKey: ["effect-summary"] });
    },
    onError: (e) => message.error(e.message),
  });

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 8, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "6px 12px" } }}>
        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
          <Space>
            <Typography.Text strong>7阶客服留资全漏斗（{funnel?.window?.start} ~ {funnel?.window?.end}）</Typography.Text>
            <Segmented value={days} onChange={setDays} options={[{ label: "7天", value: 7 }, { label: "14天", value: 14 }, { label: "30天", value: 30 }]} />
          </Space>
          <Space size={8}>
            <Typography.Text type="secondary">总消耗 ¥{Number(funnel?.cost || 0).toLocaleString()}</Typography.Text>
            <Button size="small" icon={<ThunderboltOutlined />} onClick={() => setWebhookModal(true)}>
              模拟线索 Webhook
            </Button>
            <Button size="small" type="primary" icon={<CloudUploadOutlined />} onClick={() => setCsvModal(true)}>
              导入 CRM 订单 CSV
            </Button>
          </Space>
        </Space>
      </Card>

      <Row gutter={6} className="page-fixed-bar">
        {(funnel?.stages || []).map((st) => (
          <Col key={st.key} style={{ flex: 1, minWidth: 115 }}>
            <Card size="small" styles={{ body: { padding: "6px 8px" } }}>
              <div style={{ fontSize: 11, color: "#666" }}>{st.name}</div>
              <div style={{ fontSize: 17, fontWeight: 700 }}>{Number(st.count).toLocaleString()}</div>
              <div style={{ fontSize: 11, color: "#888" }}>
                {st.rate_from_prev != null ? `转化 ${(st.rate_from_prev * 100).toFixed(1)}%` : "基准"}
                {st.unit_cost != null ? ` · ¥${st.unit_cost}` : ""}
              </div>
            </Card>
          </Col>
        ))}
      </Row>

      <div className="page-scroll-body">
        <Tabs
          size="small"
          items={[
            {
              key: "leads",
              label: "统一线索溯源池",
              children: (
                <div>
                  <Space style={{ marginBottom: 8 }}>
                    <Input.Search allowClear size="small" placeholder="搜索脱敏号码/顾问/素材/ClueID" style={{ width: 240 }} onSearch={(v) => { setLeadQ(v); setLeadPage(1); }} />
                  </Space>
                  <Table
                    size="small"
                    loading={leadsLoading}
                    rowKey="id"
                    dataSource={leadsData?.items || []}
                    pagination={{
                      current: leadPage,
                      pageSize: 10,
                      total: leadsData?.pagination?.total || 0,
                      onChange: setLeadPage,
                    }}
                    columns={[
                      { title: "日期", dataIndex: "lead_date", width: 95 },
                      { title: "渠道", dataIndex: "channel_source", width: 90, render: (v) => <Tag>{v}</Tag> },
                      { title: "Clue ID", dataIndex: "clue_id", width: 110 },
                      { title: "素材 ID", dataIndex: "material_id", width: 100 },
                      { title: "脱敏联系", dataIndex: "contact_masked", width: 115 },
                      { title: "接待顾问", dataIndex: "cs_agent_name", render: (v, r) => <Space size={4}>{v}{r.is_ai_handled && <Tag color="geekblue">AI</Tag>}</Space> },
                      { title: "首响(秒)", dataIndex: "first_response_sec", width: 85, render: (v) => (v != null ? `${v}s` : "—") },
                      {
                        title: "留资/加微",
                        width: 120,
                        render: (_v, r) => (
                          <Space size={4}>
                            {r.is_valid_lead ? <Tag color="blue">有效留资</Tag> : <Tag>未留资</Tag>}
                            {r.is_wecom_added && <Tag color="green">已加微</Tag>}
                          </Space>
                        ),
                      },
                      {
                        title: "CAPI 回传",
                        width: 110,
                        render: (_v, r) => (
                          <Button size="small" icon={<SendOutlined />} onClick={() => dispatchMut.mutate(r.id)}>
                            Dry-Run 回传
                          </Button>
                        ),
                      },
                    ]}
                  />
                </div>
              ),
            },
            {
              key: "cs",
              label: "客服留资人效榜",
              children: (
                <Table
                  size="small"
                  pagination={false}
                  rowKey="cs_agent_id"
                  dataSource={csRank?.items || []}
                  columns={[
                    { title: "客服/顾问", dataIndex: "cs_agent_name" },
                    { title: "进线会话", dataIndex: "total_sessions" },
                    { title: "AI 接待", dataIndex: "ai_sessions" },
                    { title: "平均首响(秒)", dataIndex: "avg_first_response_sec", render: (v) => (v != null ? `${v}s` : "—") },
                    { title: "有效留资", dataIndex: "valid_lead_count" },
                    { title: "留资率", dataIndex: "valid_lead_rate", render: (v) => (v != null ? `${(v * 100).toFixed(1)}%` : "—") },
                    { title: "企微加微", dataIndex: "wecom_added_count" },
                    { title: "加微率", dataIndex: "wecom_rate", render: (v) => (v != null ? `${(v * 100).toFixed(1)}%` : "—") },
                  ]}
                />
              ),
            },
            {
              key: "reconcile",
              label: "月度成交对账",
              children: (
                <Table
                  size="small"
                  pagination={false}
                  rowKey="month"
                  dataSource={reconcileData?.items || []}
                  columns={[
                    { title: "月份", dataIndex: "month", width: 100 },
                    { title: "成交总额", dataIndex: "total_amount", render: (v) => <b>¥{Number(v || 0).toLocaleString()}</b> },
                    { title: "投放归因", dataIndex: "paid_amount", render: (v) => `¥${Number(v || 0).toLocaleString()}` },
                    { title: "自然流量", dataIndex: "organic_amount", render: (v) => `¥${Number(v || 0).toLocaleString()}` },
                    { title: "未归因", dataIndex: "unattributed_amount", render: (v) => `¥${Number(v || 0).toLocaleString()}` },
                    { title: "首单金额", dataIndex: "first_amount", render: (v) => `¥${Number(v || 0).toLocaleString()}` },
                    { title: "续费金额", dataIndex: "renewal_amount", render: (v) => `¥${Number(v || 0).toLocaleString()}` },
                    { title: "总订单数", dataIndex: "order_count", width: 90 },
                  ]}
                />
              ),
            },
            {
              key: "capi",
              label: "CAPI 回传队列日志",
              children: (
                <Table
                  size="small"
                  pagination={false}
                  rowKey="id"
                  dataSource={capiLogs?.items || []}
                  columns={[
                    { title: "ID", dataIndex: "id", width: 60 },
                    { title: "渠道", dataIndex: "target_channel", width: 130 },
                    { title: "事件", dataIndex: "event_type", width: 110 },
                    { title: "幂等键", dataIndex: "dedup_key", render: (v) => <span className="ellipsis-title-cell">{v}</span> },
                    { title: "模式", dataIndex: "mode", width: 90, render: (v) => <Tag color={v === "DRY_RUN" ? "default" : "green"}>{v}</Tag> },
                    { title: "状态", dataIndex: "status", width: 90, render: (v) => <Tag color={v === "failed" ? "red" : "blue"}>{v}</Tag> },
                  ]}
                />
              ),
            },
          ]}
        />
      </div>

      <Modal title="模拟接收客服/企微线索 Webhook" open={webhookModal} onCancel={() => setWebhookModal(false)} onOk={() => webhookMut.mutate()} confirmLoading={webhookMut.isPending}>
        <Space direction="vertical" style={{ width: "100%" }}>
          <Select
            style={{ width: "100%" }}
            value={webhookChannel}
            onChange={setWebhookChannel}
            options={[
              { label: "抖音私信线索 (douyin-im)", value: "douyin_im" },
              { label: "三方客服系统 (cs-saas)", value: "cs_saas" },
              { label: "企微获客回调 (wecom-acquisition)", value: "wecom" },
            ]}
          />
          <Input addonBefore="归因素材" value={webhookMaterial} onChange={(e) => setWebhookMaterial(e.target.value)} />
          <Input addonBefore="脱敏前号码" value={webhookContact} onChange={(e) => setWebhookContact(e.target.value)} />
          <Input addonBefore="接待顾问" value={webhookAgent} onChange={(e) => setWebhookAgent(e.target.value)} />
        </Space>
      </Modal>

      <Modal title="批量导入 CRM 订单 CSV（自动重算首单/续费并失效ROI缓存）" open={csvModal} onCancel={() => setCsvModal(false)} onOk={() => csvMut.mutate()} confirmLoading={csvMut.isPending} width={660}>
        <Input.TextArea rows={7} value={csvText} onChange={(e) => setCsvText(e.target.value)} style={{ fontFamily: "monospace", fontSize: 12 }} />
      </Modal>
    </div>
  );
}
