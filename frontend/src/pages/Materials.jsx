import React, { useState } from "react";
import { DownloadOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Input, Segmented, Space, Table, Tabs, Tag, Tooltip, message } from "antd";
import { materialsApi } from "../api/modules";

const TREND_COLORS = {
  burst: "red",
  rising: "volcano",
  new_rise: "orange",
  steady: "blue",
  decay: "gold",
  drop: "default",
  stopped: "default",
};

const PATTERN_COLORS = {
  被低估: "cyan",
  有效主力: "green",
  慎用: "red",
};

export default function Materials() {
  const [board, setBoard] = useState("all");
  const [days, setDays] = useState(7);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const qc = useQueryClient();

  const { data, isFetching } = useQuery({
    queryKey: ["materials-list", board === "patterns" ? "all" : board, days, q, page],
    enabled: board !== "patterns",
    queryFn: () => materialsApi.list({ board, days, q, page, page_size: 10 }),
  });

  const { data: patternData, isFetching: patternsLoading } = useQuery({
    queryKey: ["materials-patterns", Math.max(days, 14)],
    queryFn: () => materialsApi.patterns({ days: Math.max(days, 14) }),
  });

  const tagMut = useMutation({
    mutationFn: ({ id, tag }) => materialsApi.tag(id, tag),
    onSuccess: () => {
      message.success("标注已保存");
      qc.invalidateQueries({ queryKey: ["materials-list"] });
    },
    onError: (e) => message.error(e.message),
  });

  const handleDownloadPack = async () => {
    try {
      const exportBoard = board === "patterns" ? "all" : board;
      const blob = await materialsApi.exportPack({ board: exportBoard, days });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `materials_${exportBoard}_${days}d.zip`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      message.error(e.message);
    }
  };

  const bc = data?.board_counts || {};

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", gap: 6, overflow: "hidden" }}>
      <Card size="small" className="page-fixed-bar" styles={{ body: { padding: "6px 10px" } }}>
        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
          <Tabs
            size="small"
            style={{ marginBottom: -12 }}
            activeKey={board}
            onChange={(k) => {
              setBoard(k);
              setPage(1);
            }}
            items={[
              { key: "all", label: `全部候选 (${bc.all ?? 0})` },
              { key: "now", label: `现爆素材 (${bc.now ?? 0})` },
              { key: "engaging", label: `高互动完播 (${bc.engaging ?? 0})` },
              { key: "potential", label: `潜力起量 (${bc.potential ?? 0})` },
              { key: "past", label: `曾经爆过 (${bc.past ?? 0})` },
              { key: "patterns", label: `标题钩子套路 (${(patternData?.patterns || []).length})` },
            ]}
          />
          <Space>
            <Segmented size="small" value={days} onChange={setDays} options={[{ label: "7天", value: 7 }, { label: "14天", value: 14 }, { label: "30天", value: 30 }]} />
            {board !== "patterns" && (
              <Input.Search size="small" allowClear placeholder="搜索标题/编导/剪辑" style={{ width: 170 }} onSearch={(v) => { setQ(v); setPage(1); }} />
            )}
            <Button size="small" icon={<DownloadOutlined />} onClick={handleDownloadPack}>
              导出打包 ZIP
            </Button>
          </Space>
        </Space>
      </Card>

      <div className="page-scroll-body">
        {board === "patterns" ? (
          <Table
            className="materials-patterns-table"
            size="small"
            loading={patternsLoading}
            rowKey="key"
            pagination={false}
            dataSource={patternData?.patterns || []}
            columns={[
              { title: "标题钩子套路", dataIndex: "name", width: 170 },
              {
                title: "评估评级",
                dataIndex: "status",
                width: 95,
                render: (v) => <Tag color={PATTERN_COLORS[v] || "default"}>{v}</Tag>,
              },
              { title: "命中数", dataIndex: "material_count", width: 75 },
              { title: "总消耗", dataIndex: "total_cost", width: 110, render: (v) => `¥${Number(v || 0).toLocaleString()}` },
              { title: "预算占比", dataIndex: "spend_share", width: 85, render: (v) => `${(Number(v || 0) * 100).toFixed(1)}%` },
              { title: "有效留资", dataIndex: "valid_leads", width: 80 },
              { title: "留资成本", dataIndex: "valid_lead_cost", width: 95, render: (v) => (v != null ? `¥${v}` : "—") },
              { title: "操作建议与示例", dataIndex: "advice", render: (v, r) => `${v}${r.sample_titles?.[0] ? `（例：${r.sample_titles[0].slice(0, 22)}...）` : ""}` },
            ]}
          />
        ) : (
          <Table
            className="materials-data-table"
            size="small"
            loading={isFetching}
            rowKey="group_key"
            dataSource={data?.items || []}
            pagination={{
              current: page,
              pageSize: 10,
              total: data?.pagination?.total || 0,
              onChange: setPage,
            }}
            columns={[
              {
                title: "素材标题 (按MD5跨户聚合)",
                dataIndex: "title",
                width: 240,
                render: (v, r) => (
                  <div>
                    <Tooltip title={v}>
                      <span className="ellipsis-title-cell">{v}</span>
                    </Tooltip>
                    <div style={{ fontSize: 11, color: "#888" }}>
                      {r.material_id} · 跨 {r.account_count} 户 · 编导:{r.director || "—"} / 剪辑:{r.editor || "—"}
                    </div>
                  </div>
                ),
              },
              {
                title: "趋势六档",
                dataIndex: "trend_label",
                width: 88,
                render: (v, r) => <Tag color={TREND_COLORS[r.trend_key] || "default"}>{v}</Tag>,
              },
              {
                title: "7日日均 (含窗口副行)",
                dataIndex: "avg_7d_cost",
                width: 145,
                render: (v, r) => (
                  <div>
                    <b>¥{Number(v).toLocaleString()}</b>
                    <div style={{ fontSize: 11, color: "#888" }}>{days}日均 ¥{r.win_daily_avg}</div>
                  </div>
                ),
              },
              {
                title: "3秒完播",
                dataIndex: "play_3s_rate",
                width: 85,
                render: (v) => (v != null ? `${(v * 100).toFixed(1)}%` : "—"),
              },
              {
                title: "有效留资",
                dataIndex: "valid_leads",
                width: 90,
                render: (v, r) => (
                  <div>
                    {v}
                    <div style={{ fontSize: 11, color: "#888" }}>
                      {r.valid_lead_cost != null ? `¥${r.valid_lead_cost}` : "—"}
                    </div>
                  </div>
                ),
              },
              {
                title: "潜力分与归因证据",
                dataIndex: "potential_score",
                render: (v, r) => (
                  <Tooltip title={(r.evidence || []).join("；")}>
                    <Space size={4} wrap>
                      <Tag color="purple">{v}分 (信度{r.confidence})</Tag>
                      {(r.evidence || []).slice(0, 1).map((ev, idx) => (
                        <span key={idx} style={{ fontSize: 11, color: "#666" }}>{ev}</span>
                      ))}
                    </Space>
                  </Tooltip>
                ),
              },
              {
                title: "人工标注",
                width: 110,
                render: (_v, r) => (
                  <Tag
                    color={r.manual_tag === "值得复制" ? "green" : "default"}
                    style={{ cursor: "pointer" }}
                    onClick={() => tagMut.mutate({ id: r.material_id, tag: r.manual_tag === "值得复制" ? "" : "值得复制" })}
                  >
                    {r.manual_tag || "点此标爆款"}
                  </Tag>
                ),
              },
            ]}
          />
        )}
      </div>
    </div>
  );
}
