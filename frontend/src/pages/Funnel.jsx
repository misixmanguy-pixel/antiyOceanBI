import React, { useState } from "react";
import { SendOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Col, Input, Row, Segmented, Space, Table, Tabs, Tag, Typography, message } from "antd";
import { funnelApi } from "../api/modules";

export default function Funnel() {
  const [days, setDays] = useState(14);
  const [leadQ, setLeadQ] = useState("");
  const [leadPage, setLeadPage] = useState(1);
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

  const dispatchMut = useMutation({
    mutationFn: (leadId) =>
      funnelApi.dispatchCapi({ lead_id: leadId, event_type: "consult_clue", target_channel: "EVENT_MANAGER", mode: "DRY_RUN" }),
    onSuccess: (res) => {
      message.success(res.deduplicated ? `已幂等去重 (${res.status})` : `CAPI 模拟回传完成 (${res.status})`);
      qc.invalidateQueries({ queryKey: ["capi-logs"] });
    },
    onError: (e) => message.error(e.message),
  });

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 8, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "6px 12px" } }}>
        <Space style={{ width: "100%", justifyContent: "space-between" }}>
          <Space>
            <Typography.Text strong>7阶客服留资全漏斗（{funnel?.window?.start} ~ {funnel?.window?.end}）</Typography.Text>
            <Segmented value={days} onChange={setDays} options={[{ label: "7天", value: 7 }, { label: "14天", value: 14 }, { label: "30天", value: 30 }]} />
          </Space>
          <Typography.Text type="secondary">总消耗 ¥{Number(funnel?.cost || 0).toLocaleString()}</Typography.Text>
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
    </div>
  );
}
