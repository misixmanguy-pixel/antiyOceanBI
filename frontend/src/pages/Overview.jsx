import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Card, Col, Row, Segmented, Space, Statistic, Table, Tag, Typography } from "antd";
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { reportsApi, systemApi } from "../api/modules";

export default function Overview() {
  const [days, setDays] = useState(7);

  const { data: overview, isLoading } = useQuery({
    queryKey: ["overview", days],
    queryFn: () => reportsApi.overview({ days }),
  });

  const { data: selfcheck } = useQuery({
    queryKey: ["selfcheck"],
    queryFn: systemApi.selfcheck,
  });

  const { data: realtime } = useQuery({
    queryKey: ["realtime-board"],
    queryFn: () => reportsApi.realtime(),
    refetchInterval: 60000,
  });

  const s = overview?.summary || {};
  const rt = overview?.realtime_today;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <Card size="small">
        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
          <Space>
            <Typography.Text strong>统计周期（已截断至 T-1 消耗最新日 {overview?.cost_latest || "—"}）：</Typography.Text>
            <Segmented
              value={days}
              onChange={setDays}
              options={[
                { label: "近 7 天", value: 7 },
                { label: "近 14 天", value: 14 },
                { label: "近 30 天", value: 30 },
              ]}
            />
          </Space>
          <Space wrap>
            {(selfcheck?.checks || []).map((c) => (
              <Tag key={c.key} color={c.level === "error" ? "red" : c.level === "warn" ? "orange" : "green"}>
                {c.label}: {c.detail}
              </Tag>
            ))}
          </Space>
        </Space>
      </Card>

      <Row gutter={12}>
        <Col xs={12} md={6}>
          <Card size="small" loading={isLoading}>
            <Statistic title="T-1 离线总消耗 (元)" value={s.cost ?? 0} precision={2} prefix="¥" />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={isLoading}>
            <Statistic title="客服有效留资 (T-1 口径)" value={s.valid_leads ?? 0} />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              留资成本：{s.valid_lead_cost != null ? `¥${s.valid_lead_cost}` : "—"}
            </Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={isLoading}>
            <Statistic title="综合点击率 CTR" value={s.ctr != null ? (s.ctr * 100).toFixed(2) : "—"} suffix={s.ctr != null ? "%" : ""} />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              曝光 {s.impressions ?? 0} · 点击 {s.clicks ?? 0}
            </Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small" loading={isLoading} style={{ background: "#f0f9ff", borderColor: "#bae6fd" }}>
            <Statistic
              title={<span>今日实时消耗 (T) <Tag color="blue">不与 T-1 混加</Tag></span>}
              value={rt?.cost ?? realtime?.total?.cost ?? 0}
              precision={2}
              prefix="¥"
            />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {rt ? `采样于 ${rt.stat_date}（仅含投放与互动）` : realtime?.is_fallback_snapshot ? `降级快照 ${realtime.stat_date}` : "今日暂无实时采样"}
            </Typography.Text>
          </Card>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={24} lg={16}>
          <Card size="small" title="AD + 千川 每日消耗与有效留资趋势 (T-1)">
            <div style={{ width: "100%", height: 270 }}>
              <ResponsiveContainer>
                <ComposedChart data={overview?.trend || []}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="left" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar yAxisId="left" dataKey="cost" name="消耗(元)" fill="#1677ff" radius={[3, 3, 0, 0]} />
                  <Line yAxisId="right" type="monotone" dataKey="valid_leads" name="有效留资" stroke="#cf1322" strokeWidth={2} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card size="small" title="分引擎大盘拆解 (AD 升级版 vs 千川)">
            <Table
              size="small"
              pagination={false}
              rowKey="engine_type"
              dataSource={overview?.engine_breakdown || []}
              columns={[
                {
                  title: "引擎",
                  dataIndex: "engine_type",
                  render: (v) => <Tag color={v === "QIANCHUAN" ? "purple" : "blue"}>{v === "QIANCHUAN" ? "巨量千川" : "巨量AD"}</Tag>,
                },
                { title: "消耗(元)", dataIndex: "cost", render: (v) => `¥${Number(v).toLocaleString()}` },
                { title: "点击", dataIndex: "clicks" },
                { title: "平台GMV", dataIndex: "platform_gmv", render: (v) => (v > 0 ? `¥${Number(v).toLocaleString()}` : "—") },
              ]}
            />
            <Alert
              style={{ marginTop: 10 }}
              type="info"
              showIcon
              message="今日实时(T) 与 离线日报(T-1) 严禁跨口径相加；千川乘方切换日需区分整体消耗与综合成本。"
            />
          </Card>
        </Col>
      </Row>
    </div>
  );
}
