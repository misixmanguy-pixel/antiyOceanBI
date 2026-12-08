import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Card, Segmented, Select, Space, Table, Tag, Tooltip, Typography } from "antd";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from "recharts";
import { reportsApi } from "../api/modules";

const SERIES_COLORS = ["#1677ff", "#cf1322", "#389e0d", "#722ed1"];

export default function PivotBI() {
  const [granularity, setGranularity] = useState("week");
  const [rowDim, setRowDim] = useState("account");
  const [metric, setMetric] = useState("cost");
  const [days, setDays] = useState(30);
  const [selectedKeys, setSelectedKeys] = useState([]);

  const { data: pivot, isFetching } = useQuery({
    queryKey: ["reports-pivot", granularity, rowDim, metric, days],
    queryFn: () => reportsApi.pivot({ granularity, row_dim: rowDim, metric, days }),
  });

  const timelineDim = rowDim === "director" ? "account" : rowDim;
  const timelineMetric = metric === "conversions" || metric === "first_amount" ? "cost" : metric;
  const { data: timeline } = useQuery({
    queryKey: ["reports-timeline", timelineDim, timelineMetric, days, selectedKeys],
    queryFn: () =>
      reportsApi.timeline({
        row_dim: timelineDim,
        metric: timelineMetric,
        days: Math.min(days, 30),
        object_keys: rowDim === "director" ? undefined : selectedKeys.length ? selectedKeys : undefined,
      }),
  });

  const chartData = useMemo(() => {
    const dates = timeline?.dates || [];
    const series = timeline?.series || [];
    return dates.map((dt, idx) => {
      const point = { date: dt.slice(5) };
      series.forEach((s) => {
        point[s.label] = s.points?.[idx]?.value ?? 0;
      });
      return point;
    });
  }, [timeline]);

  const toggleObjectKey = (key) => {
    if (rowDim === "director") return;
    setSelectedKeys((prev) => {
      if (prev.includes(key)) return prev.filter((k) => k !== key);
      if (prev.length >= 4) return [...prev.slice(1), key];
      return [...prev, key];
    });
  };

  const columns = useMemo(() => {
    const base = [
      {
        title: "分析对象 (点击高亮时序≤4)",
        dataIndex: "label",
        fixed: "left",
        width: 210,
        render: (val, row) => {
          const active = selectedKeys.includes(row.key);
          return (
            <Space size={4} style={{ cursor: rowDim === "director" ? "default" : "pointer" }} onClick={() => toggleObjectKey(row.key)}>
              {active && <Tag color="blue">已选</Tag>}
              <Tooltip title={val}>
                <span className="ellipsis-title-cell">{val}</span>
              </Tooltip>
            </Space>
          );
        },
      },
      {
        title: "合计",
        dataIndex: "total",
        width: 110,
        render: (v) => <b>{metric.includes("cost") || metric.includes("amount") || metric.includes("gmv") ? `¥${Number(v || 0).toLocaleString()}` : Number(v || 0).toLocaleString()}</b>,
      },
      {
        title: "最近环比",
        dataIndex: "mom_pct",
        width: 120,
        render: (v, r) => (
          <Space size={4}>
            <span className={v > 0 ? "metric-up" : v < 0 ? "metric-down" : ""}>
              {v != null ? `${v > 0 ? "+" : ""}${v}%` : "—"}
            </span>
            {!r.comparable && <Tag color="orange">不可比</Tag>}
          </Space>
        ),
      },
    ];

    const dynCols = (pivot?.columns || []).map((col) => ({
      title: (
        <Tooltip title={`覆盖 ${col.days_covered} 天${!col.comparable ? "（周期不完整）" : ""}`}>
          <span>
            {col.key}
            {!col.comparable ? "*" : ""}
          </span>
        </Tooltip>
      ),
      key: col.key,
      width: 105,
      render: (_v, row) => {
        const cell = row.cells?.[col.key] || { value: 0, heat_score: 0 };
        const alpha = cell.heat_score > 0 ? (0.06 + cell.heat_score * 0.34).toFixed(2) : 0;
        return (
          <div
            style={{
              background: alpha ? `rgba(207, 19, 34, ${alpha})` : "transparent",
              padding: "2px 6px",
              borderRadius: 4,
              textAlign: "right",
            }}
          >
            {Number(cell.value || 0).toLocaleString()}
          </div>
        );
      },
    }));

    return [...base, ...dynCols];
  }, [pivot, metric, rowDim, selectedKeys]);

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 6, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "6px 10px" } }}>
        <Space wrap size={10} style={{ width: "100%", justifyContent: "space-between" }}>
          <Space wrap size={8}>
            <Typography.Text strong>透视粒度:</Typography.Text>
            <Segmented
              size="small"
              value={granularity}
              onChange={setGranularity}
              options={[
                { label: "按日", value: "day" },
                { label: "按周", value: "week" },
                { label: "按月", value: "month" },
                { label: "汇总", value: "total" },
              ]}
            />
            <Select
              size="small"
              style={{ width: 120 }}
              value={rowDim}
              onChange={(v) => {
                setRowDim(v);
                setSelectedKeys([]);
              }}
              options={[
                { label: "按广告账户", value: "account" },
                { label: "按所属项目", value: "project" },
                { label: "按投放引擎", value: "engine" },
                { label: "按编导", value: "director" },
                { label: "按素材", value: "material" },
              ]}
            />
            <Select
              size="small"
              style={{ width: 125 }}
              value={metric}
              onChange={setMetric}
              options={[
                { label: "消耗 (元)", value: "cost" },
                { label: "曝光次数", value: "impressions" },
                { label: "点击次数", value: "clicks" },
                { label: "有效留资", value: "valid_leads" },
                { label: "首单成交(元)", value: "first_amount" },
                { label: "平台 GMV", value: "platform_gmv" },
              ]}
            />
            <Segmented
              size="small"
              value={days}
              onChange={setDays}
              options={[
                { label: "7天", value: 7 },
                { label: "14天", value: 14 },
                { label: "30天", value: 30 },
                { label: "90天", value: 90 },
              ]}
            />
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            总计: {Number(pivot?.grand_total || 0).toLocaleString()} · 对数热力缩放 (防头部极端值压扁中腰部)
          </Typography.Text>
        </Space>
      </Card>

      {pivot?.mom_warning && (
        <Alert className="page-fixed-bar" type="warning" style={{ padding: "4px 10px" }} message={pivot.mom_warning} />
      )}

      <div className="page-scroll-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <Card size="small" title="对数热力交叉矩阵" styles={{ body: { padding: 8 } }}>
          <Table
            className="pivot-matrix-table"
            size="small"
            loading={isFetching}
            rowKey="key"
            scroll={{ x: "max-content" }}
            pagination={{ pageSize: 8 }}
            dataSource={pivot?.rows || []}
            columns={columns}
          />
        </Card>

        <Card
          size="small"
          title={`多对象同期趋势对比（最多 4 项：${(timeline?.series || []).map((s) => s.label).join(" / ") || "自动取 Top4"}）`}
          styles={{ body: { height: 220, padding: "8px 12px" } }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="date" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <ChartTooltip />
              <Legend />
              {(timeline?.series || []).map((s, idx) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.label}
                  stroke={SERIES_COLORS[idx % SERIES_COLORS.length]}
                  strokeWidth={2}
                  dot={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </Card>
      </div>
    </div>
  );
}
