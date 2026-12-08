import React, { useState } from "react";
import { DownloadOutlined, EyeOutlined, InfoCircleOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import {
  Alert,
  Button,
  Card,
  Drawer,
  Input,
  Modal,
  Segmented,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from "recharts";
import { effectApi } from "../api/modules";

export default function Effect() {
  const [days, setDays] = useState(14);
  const [accounts, setAccounts] = useState([]);
  const [projectId, setProjectId] = useState(undefined);
  const [dims, setDims] = useState(["material"]);
  const [zeroOrder, setZeroOrder] = useState("all");
  const [searchQ, setSearchQ] = useState("");
  const [sortBy, setSortBy] = useState("cost");
  const [sortDir, setSortDir] = useState("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(12);
  const [caliberOpen, setCaliberOpen] = useState(false);
  const [detailRow, setDetailRow] = useState(null);

  const { data: meta } = useQuery({
    queryKey: ["effect-meta"],
    queryFn: effectApi.meta,
  });

  const queryParams = {
    days,
    accounts: accounts.length ? accounts : undefined,
    project_id: projectId,
    dims,
    zero_order: zeroOrder,
    q: searchQ,
    sort_by: sortBy,
    sort_dir: sortDir,
    page,
    page_size: pageSize,
  };

  const { data, isFetching } = useQuery({
    queryKey: ["effect-summary", queryParams],
    queryFn: () => effectApi.summary(queryParams),
  });

  const { data: weeklyData } = useQuery({
    queryKey: ["effect-weekly-trend", accounts, projectId],
    queryFn: () =>
      effectApi.weeklyTrend({
        accounts: accounts.length ? accounts : undefined,
        project_id: projectId,
        weeks: 8,
      }),
  });

  const { data: detailData, isFetching: detailLoading } = useQuery({
    queryKey: ["effect-detail", detailRow?.row_key, dims, days, accounts, projectId],
    enabled: Boolean(detailRow),
    queryFn: () =>
      effectApi.detail(detailRow.row_key, {
        dims,
        days,
        accounts: accounts.length ? accounts : undefined,
        project_id: projectId,
      }),
  });

  const s = data?.summary || {};
  const rec = data?.reconcile || {};
  const zc = data?.zero_counts || {};
  const dp = s.days_profile || {};
  const hasMaterialDim = (data?.dims || dims).includes("material");

  const handleExport = async () => {
    const blob = await effectApi.exportCsv(queryParams);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "effect_roi_export.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const columns = [
    {
      title: "分析维度对象",
      dataIndex: "label",
      width: 240,
      render: (val, row) => (
        <Space size={4}>
          <Tooltip title={`${val} (${row.row_key})`}>
            <a onClick={() => setDetailRow(row)} className="ellipsis-title-cell">
              {val}
            </a>
          </Tooltip>
          {hasMaterialDim && row.roi_early && (
            <Tooltip title={`已投 ${row.days_running} 天 < 90天P90成熟期 (${data?.mature_after_days} 天)，客户尚在决策期`}>
              <Tag color="gold">新</Tag>
            </Tooltip>
          )}
        </Space>
      ),
    },
    ...(hasMaterialDim
      ? [
          {
            title: "起量日",
            dataIndex: "first_cost_date",
            width: 105,
            render: (v, r) => (v ? `${v} (${r.days_running}天)` : "—"),
          },
        ]
      : []),
    {
      title: "消耗(元)",
      dataIndex: "cost",
      sorter: true,
      sortOrder: sortBy === "cost" ? (sortDir === "asc" ? "ascend" : "descend") : null,
      render: (v) => `¥${Number(v || 0).toLocaleString()}`,
    },
    {
      title: "有效留资",
      dataIndex: "valid_leads",
      sorter: true,
      sortOrder: sortBy === "valid_leads" ? (sortDir === "asc" ? "ascend" : "descend") : null,
    },
    {
      title: "首次成交",
      dataIndex: "first_amount",
      sorter: true,
      sortOrder: sortBy === "first_amount" ? (sortDir === "asc" ? "ascend" : "descend") : null,
      render: (v) => `¥${Number(v || 0).toLocaleString()}`,
    },
    {
      title: "首次 ROI",
      dataIndex: "roi_first",
      sorter: true,
      sortOrder: sortBy === "roi_first" ? (sortDir === "asc" ? "ascend" : "descend") : null,
      render: (v, r) => (
        <Tooltip title={`首次成交 ¥${r.first_amount} ÷ 消耗 ¥${r.cost}`}>
          <span className={v >= 1 ? "metric-up" : ""}>{v != null ? v.toFixed(2) : "—"}</span>
        </Tooltip>
      ),
    },
    {
      title: "综合 ROI",
      dataIndex: "roi_all",
      sorter: true,
      sortOrder: sortBy === "roi_all" ? (sortDir === "asc" ? "ascend" : "descend") : null,
      render: (v, r) => (
        <Tooltip title={`综合成交(首单+续费) ¥${r.all_amount} ÷ 消耗 ¥${r.cost}`}>
          <span className={v >= 1 ? "metric-up" : ""}>{v != null ? v.toFixed(2) : "—"}</span>
        </Tooltip>
      ),
    },
    {
      title: "当期 ROI",
      dataIndex: "roi_cur",
      sorter: true,
      sortOrder: sortBy === "roi_cur" ? (sortDir === "asc" ? "ascend" : "descend") : null,
      render: (v, r) => (
        <Tooltip title={`当期成交 ¥${r.cur_amount} ÷ 消耗 ¥${r.cost}（双日期约束）`}>
          <span>{v != null ? v.toFixed(2) : "—"}</span>
        </Tooltip>
      ),
    },
    {
      title: "成熟 ROI(参考)",
      dataIndex: "roi_mature",
      render: (v, r) => (
        <Tooltip title={`进线客户全部成交 ¥${r.mature_amount} ÷ 消耗 ¥${r.cost}`}>
          <span>{v != null ? v.toFixed(2) : "—"}</span>
        </Tooltip>
      ),
    },
    {
      title: "下钻",
      width: 72,
      render: (_v, row) => (
        <Button size="small" type="link" icon={<EyeOutlined />} onClick={() => setDetailRow(row)}>
          详情
        </Button>
      ),
    },
  ];

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 6, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "6px 10px" } }}>
        <Space wrap size={8} style={{ width: "100%", justifyContent: "space-between" }}>
          <Space wrap size={8}>
            <Segmented
              size="small"
              value={days}
              onChange={(v) => {
                setDays(v);
                setPage(1);
              }}
              options={[
                { label: "7天", value: 7 },
                { label: "14天", value: 14 },
                { label: "30天", value: 30 },
                { label: "90天", value: 90 },
              ]}
            />
            <Select
              className="effect-account-select"
              mode="multiple"
              allowClear
              size="small"
              maxTagCount={1}
              style={{ minWidth: 160 }}
              placeholder="筛选账户(范围)"
              value={accounts}
              onChange={(v) => {
                setAccounts(v);
                setPage(1);
              }}
              options={(meta?.candidate_accounts || []).map((a) => ({ label: a.name, value: a.id }))}
            />
            <Select
              className="effect-project-select"
              allowClear
              size="small"
              style={{ width: 140 }}
              placeholder="筛选项目"
              value={projectId}
              onChange={(v) => {
                setProjectId(v);
                setPage(1);
              }}
              options={(meta?.candidate_projects || []).map((p) => ({ label: p.name, value: p.id }))}
            />
            <Select
              className="effect-dim-select"
              mode="multiple"
              size="small"
              maxCount={meta?.max_dims || 2}
              style={{ minWidth: 170 }}
              placeholder="分组维度(最多2个)"
              value={dims}
              onChange={(v) => {
                if (v.length) {
                  setDims(v);
                  setPage(1);
                }
              }}
              options={(meta?.dimensions || []).map((d) => ({ label: d.label, value: d.key }))}
            />
            <Select
              className="effect-zero-filter"
              size="small"
              style={{ width: 140 }}
              value={zeroOrder}
              onChange={(v) => {
                setZeroOrder(v);
                setPage(1);
              }}
              options={[
                { label: `全部行 (${zc.all ?? 0})`, value: "all" },
                { label: `零成交 (${zc.zero ?? 0})`, value: "zero" },
                { label: `有成交 (${zc.has_order ?? 0})`, value: "has_order" },
              ]}
            />
            <Input.Search
              className="effect-search-input"
              size="small"
              allowClear
              placeholder="搜索素材/账户/编导"
              style={{ width: 160 }}
              onSearch={(val) => {
                setSearchQ(val);
                setPage(1);
              }}
            />
          </Space>
          <Space size={6}>
            <Button size="small" icon={<InfoCircleOutlined />} onClick={() => setCaliberOpen(true)}>
              四口径说明
            </Button>
            <Button size="small" icon={<DownloadOutlined />} onClick={handleExport}>
              导出 CSV
            </Button>
          </Space>
        </Space>
      </Card>

      {/* 四口径汇总卡片 + 转化周期分布 */}
      <div className="page-fixed-bar" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <Card size="small" style={{ flex: 1, minWidth: 140 }} styles={{ body: { padding: "6px 10px" } }}>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>首次 ROI (首单/成交日)</Typography.Text>
          <div style={{ fontSize: 18, fontWeight: 700 }} className="effect-kpi-card">
            {s.roi_first != null ? s.roi_first.toFixed(2) : "—"}
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>¥{Number(s.paid_first_amount || 0).toLocaleString()}</Typography.Text>
        </Card>
        <Card size="small" style={{ flex: 1, minWidth: 140 }} styles={{ body: { padding: "6px 10px" } }}>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>综合 ROI (全单/成交日)</Typography.Text>
          <div style={{ fontSize: 18, fontWeight: 700 }} className="effect-kpi-card">
            {s.roi_all != null ? s.roi_all.toFixed(2) : "—"}
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>¥{Number(s.paid_all_amount || 0).toLocaleString()}</Typography.Text>
        </Card>
        <Card size="small" style={{ flex: 1, minWidth: 140 }} styles={{ body: { padding: "6px 10px" } }}>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>当期 ROI (双日期约束)</Typography.Text>
          <div style={{ fontSize: 18, fontWeight: 700 }} className="effect-kpi-card">
            {s.roi_cur != null ? s.roi_cur.toFixed(2) : "—"}
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>¥{Number(s.paid_cur_amount || 0).toLocaleString()}</Typography.Text>
        </Card>
        <Card size="small" style={{ flex: 1, minWidth: 140 }} styles={{ body: { padding: "6px 10px" } }}>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>成熟 ROI (进线日全收)</Typography.Text>
          <div style={{ fontSize: 18, fontWeight: 700 }} className="effect-kpi-card">
            {s.roi_mature != null ? s.roi_mature.toFixed(2) : "—"}
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>¥{Number(s.paid_mature_amount || 0).toLocaleString()}</Typography.Text>
        </Card>
        <Card size="small" style={{ flex: 1.2, minWidth: 180 }} styles={{ body: { padding: "6px 10px" } }}>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>转化天数画像 (投放首单 n={dp.n ?? 0})</Typography.Text>
          <div style={{ fontSize: 15, fontWeight: 600 }}>
            中位 {dp.median ?? "—"} 天 · P90 {dp.p90 ?? "—"} 天
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>
            成熟期阈值 {data?.mature_after_days ?? 18} 天
          </Typography.Text>
        </Card>
      </div>

      {/* 周度趋势固定条（flex: 0 0 auto，45s TTL缓存支持） */}
      <Card
        size="small"
        className="page-fixed-bar effect-weekly-bar"
        styles={{ body: { padding: "5px 10px", display: "flex", alignItems: "center", gap: 8, overflowX: "auto", whiteSpace: "nowrap" } }}
      >
        <Typography.Text strong style={{ fontSize: 12 }}>周度 ROI 趋势:</Typography.Text>
        {(weeklyData?.items || []).map((wk) => (
          <Tag key={wk.week} color={wk.roi_first >= 1 ? "red" : "blue"} style={{ margin: 0 }}>
            {wk.week}: 耗¥{Number(wk.cost).toLocaleString()} · 首次ROI {wk.roi_first != null ? wk.roi_first.toFixed(2) : "—"}
          </Tag>
        ))}
        {!(weeklyData?.items || []).length && <Typography.Text type="secondary" style={{ fontSize: 12 }}>暂无周度趋势</Typography.Text>}
      </Card>

      {/* 单行勾稽条（Handbook 07 §5） */}
      <Alert
        className="page-fixed-bar effect-reconcile-bar"
        type="info"
        style={{ padding: "4px 10px" }}
        message={
          <span style={{ fontSize: 12 }}>
            <b>首次成交合计</b> ¥{Number(rec.total_first_amount || 0).toLocaleString()} = 投放 ¥{Number(rec.paid_first_amount || 0).toLocaleString()} + 自然流 ¥{Number(rec.organic_first_amount || 0).toLocaleString()} + 未归因 ¥{Number(rec.unattributed_first_amount || 0).toLocaleString()}
            {" ｜ "}全口径 ROI(含自然流) {rec.full_caliber_roi != null ? rec.full_caliber_roi.toFixed(2) : "—"}
            {" ｜ "}消耗覆盖率 {rec.cost_coverage_pct ?? 100}%（窗口 {data?.window?.start} ~ {data?.window?.end}）
            {zeroOrder !== "all" ? " ｜ 注意：零成交筛选仅作用于下表，汇总卡为全周期全量" : ""}
          </span>
        }
      />

      {/* 数据表格 */}
      <div className="page-scroll-body">
        <Table
          className="effect-data-table"
          size="small"
          loading={isFetching}
          rowKey="row_key"
          dataSource={data?.items || []}
          columns={columns}
          onChange={(_pag, _filters, sorter) => {
            if (sorter && sorter.field) {
              setSortBy(String(sorter.field));
              setSortDir(sorter.order === "ascend" ? "asc" : "desc");
              setPage(1);
            }
          }}
          pagination={{
            current: page,
            pageSize,
            total: data?.pagination?.total || 0,
            showSizeChanger: true,
            pageSizeOptions: ["10", "12", "20", "50"],
            showTotal: (tot) => `共 ${tot} 行（服务端全量分页）`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
            },
          }}
        />
      </div>

      <Modal title="四口径 ROI 官方定义（由后端 /meta 下发）" open={caliberOpen} footer={null} onCancel={() => setCaliberOpen(false)} width={720}>
        <Table
          size="small"
          pagination={false}
          rowKey="key"
          dataSource={meta?.roi || []}
          columns={[
            { title: "口径名称", dataIndex: "name", width: 100 },
            { title: "分子范围", dataIndex: "numerator" },
            { title: "归期方式", dataIndex: "period_rule", width: 140 },
            {
              title: "跨期可加",
              dataIndex: "cross_period_additive",
              width: 90,
              render: (v) => (v ? <Tag color="green">可加</Tag> : <Tag color="orange">不可加</Tag>),
            },
            { title: "回答问题", dataIndex: "question" },
          ]}
        />
      </Modal>

      <Drawer
        title={`对象逐日下钻详情：${detailRow?.label || ""}`}
        open={Boolean(detailRow)}
        onClose={() => setDetailRow(null)}
        width={680}
      >
        {detailRow && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {detailData?.material && (
              <Card size="small" title="素材档案">
                <Space wrap>
                  <Tag>ID: {detailData.material.material_id}</Tag>
                  <Tag>MD5: {detailData.material.material_md5}</Tag>
                  <Tag>编导: {detailData.material.director || "—"}</Tag>
                  <Tag>剪辑: {detailData.material.editor || "—"}</Tag>
                  {detailData.material.manual_tag && <Tag color="green">{detailData.material.manual_tag}</Tag>}
                </Space>
              </Card>
            )}
            <Card size="small" title="逐日消耗 vs 成交趋势" loading={detailLoading} styles={{ body: { height: 210 } }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={detailData?.daily_trend || []}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <ChartTooltip />
                  <Legend />
                  <Line type="monotone" dataKey="cost" name="消耗(元)" stroke="#1677ff" dot={false} />
                  <Line type="monotone" dataKey="first_amount" name="首单成交(元)" stroke="#cf1322" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </Card>
            <Card size="small" title={`关联成交订单 (${(detailData?.recent_orders || []).length})`}>
              <Table
                size="small"
                pagination={{ pageSize: 5 }}
                rowKey="external_order_id"
                dataSource={detailData?.recent_orders || []}
                columns={[
                  { title: "订单号", dataIndex: "external_order_id", width: 120 },
                  { title: "成交日", dataIndex: "buy_date", width: 95 },
                  { title: "进线日", dataIndex: "lead_date", width: 95 },
                  { title: "周期(天)", dataIndex: "conv_days", width: 75, render: (v) => (v != null ? `${v}d` : "—") },
                  { title: "金额", dataIndex: "amount_yuan", render: (v) => `¥${v}` },
                  { title: "首/续", dataIndex: "is_first_order", width: 65, render: (v) => (v ? <Tag color="blue">首单</Tag> : <Tag>续费</Tag>) },
                ]}
              />
            </Card>
          </div>
        )}
      </Drawer>
    </div>
  );
}
