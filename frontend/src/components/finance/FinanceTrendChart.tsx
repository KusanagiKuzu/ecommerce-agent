import * as React from "react";
import * as echarts from "echarts";
import type { FinanceDailyPoint } from "@/api/operations";
import { formatMoney, formatRoi } from "@/lib/utils";

interface FinanceTrendChartProps {
  daily: FinanceDailyPoint[];
}

export function FinanceTrendChart({ daily }: FinanceTrendChartProps) {
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const chartRef = React.useRef<echarts.ECharts | null>(null);
  const [selectedIdx, setSelectedIdx] = React.useState<number>(
    Math.max(0, daily.length - 1),
  );

  React.useEffect(() => {
    setSelectedIdx(Math.max(0, daily.length - 1));
  }, [daily.length]);

  React.useEffect(() => {
    const el = containerRef.current;
    if (!el || daily.length === 0) return;

    const chart = echarts.init(el);
    chartRef.current = chart;

    const render = () => {
      const styles = getComputedStyle(document.documentElement);
      const textColor = styles.getPropertyValue("--muted-foreground").trim() || "#64748b";
      const borderColor = styles.getPropertyValue("--border-subtle").trim() || "#edf2f7";
      const surfaceColor = styles.getPropertyValue("--surface").trim() || "#ffffff";
      const inkColor = styles.getPropertyValue("--foreground").trim() || "#0f172a";

      const dates = daily.map((d) => d.date.slice(5));
      const sales = daily.map((d) => d.sales);
      const gross = daily.map((d) => d.gross_profit);
      const net = daily.map((d) => d.net_profit);
      const ad = daily.map((d) => d.ad_spend);

      chart.setOption({
        animationDuration: 300,
        grid: { left: 54, right: 16, top: 18, bottom: 28 },
        tooltip: {
          trigger: "axis",
          backgroundColor: surfaceColor,
          borderColor: borderColor,
          borderWidth: 1,
          textStyle: { color: inkColor, fontSize: 12 },
          axisPointer: {
            type: "shadow",
            shadowStyle: { color: "rgba(35, 87, 197, 0.05)" },
          },
          formatter: (params: unknown) => {
            const list = Array.isArray(params) ? params : [];
            if (!list.length) return "";
            const idx = (list[0] as { dataIndex?: number }).dataIndex ?? 0;
            const point = daily[idx];
            if (!point) return "";
            const row = (color: string, label: string, val: string) =>
              `<div style="display:flex;align-items:center;justify-content:space-between;gap:16px;margin-top:4px">
                <span style="display:inline-flex;align-items:center;gap:6px;color:${textColor}">
                  <i style="width:8px;height:8px;border-radius:2px;background:${color};display:inline-block"></i>${label}
                </span>
                <strong style="font-variant-numeric:tabular-nums">${val}</strong>
              </div>`;
            const roiStr =
              point.ad_roi != null || point.breakeven_roi != null
                ? `${formatRoi(point.ad_roi) ?? "缺失"} / ${formatRoi(point.breakeven_roi) ?? "缺失"}`
                : "字段缺失";
            return `
              <div style="min-width:190px">
                <div style="font-weight:600;margin-bottom:6px">${point.date}</div>
                ${row("#60a5fa", "销售额", formatMoney(point.sales) ?? "字段缺失")}
                ${row("#10b981", "毛利", formatMoney(point.gross_profit) ?? "字段缺失")}
                ${row("#7c3aed", "净利", formatMoney(point.net_profit) ?? "字段缺失")}
                ${row("#f59e0b", "广告费", formatMoney(point.ad_spend) ?? "字段缺失")}
                <div style="margin-top:6px;padding-top:6px;border-top:1px solid ${borderColor};display:flex;justify-content:space-between;gap:12px;font-size:11.5px">
                  <span style="color:${textColor}">推广 / 保本 ROI</span>
                  <strong style="font-variant-numeric:tabular-nums">${roiStr}</strong>
                </div>
              </div>
            `;
          },
        },
        xAxis: {
          type: "category",
          data: dates,
          axisLine: { lineStyle: { color: borderColor } },
          axisTick: { show: false },
          axisLabel: { color: textColor, fontSize: 11.5, margin: 10 },
        },
        yAxis: {
          type: "value",
          splitNumber: 4,
          splitLine: { lineStyle: { color: borderColor, type: "dashed" } },
          axisLabel: {
            color: textColor,
            fontSize: 11,
            formatter: (v: number) =>
              Math.abs(v) >= 10000 ? `${(v / 10000).toFixed(1)}万` : v.toLocaleString("zh-CN"),
          },
        },
        series: [
          {
            name: "销售额",
            type: "bar",
            barMaxWidth: 34,
            itemStyle: {
              color: "rgba(96, 165, 250, 0.28)",
              borderColor: "rgba(59, 130, 246, 0.55)",
              borderWidth: 1,
              borderRadius: [5, 5, 0, 0],
            },
            data: sales,
          },
          {
            name: "毛利",
            type: "line",
            symbol: "circle",
            symbolSize: 7,
            connectNulls: false,
            lineStyle: { width: 2.2, color: "#10b981" },
            itemStyle: { color: "#10b981", borderColor: surfaceColor, borderWidth: 1.5 },
            data: gross,
          },
          {
            name: "净利",
            type: "line",
            symbol: "circle",
            symbolSize: 7,
            connectNulls: false,
            lineStyle: { width: 2.2, color: "#7c3aed" },
            itemStyle: { color: "#7c3aed", borderColor: surfaceColor, borderWidth: 1.5 },
            data: net,
          },
          {
            name: "广告费",
            type: "line",
            symbol: "circle",
            symbolSize: 7,
            connectNulls: false,
            lineStyle: { width: 2.2, color: "#f59e0b" },
            itemStyle: { color: "#f59e0b", borderColor: surfaceColor, borderWidth: 1.5 },
            data: ad,
          },
        ],
      });
    };

    render();

    chart.on("mouseover", (params: { dataIndex?: number }) => {
      if (typeof params.dataIndex === "number") {
        setSelectedIdx(params.dataIndex);
      }
    });

    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el);

    const mo = new MutationObserver(() => render());
    mo.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme"],
    });

    return () => {
      ro.disconnect();
      mo.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, [daily]);

  if (daily.length === 0) {
    return (
      <div className="flex h-[240px] items-center justify-center rounded-lg border border-dashed border-border bg-surface-subtle/50 text-xs text-muted-foreground">
        暂无近 30 天财务趋势数据，导入经营表后自动生成。
      </div>
    );
  }

  const active = daily[selectedIdx] ?? daily[daily.length - 1];

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border-subtle bg-surface p-2">
        <div ref={containerRef} className="h-[236px] w-full" />
      </div>

      {active && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border-subtle bg-surface-subtle/60 px-3 py-2 text-xs tabular-nums">
          <span className="rounded-full border border-border bg-surface px-2.5 py-0.5 font-semibold text-foreground">
            {active.date}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-foreground-secondary">
            <i className="h-2 w-2 rounded-full bg-blue-400" />
            销售额 <strong className="text-foreground">{formatMoney(active.sales) ?? "字段缺失"}</strong>
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-foreground-secondary">
            <i className="h-2 w-2 rounded-full bg-emerald-500" />
            毛利 <strong className="text-foreground">{formatMoney(active.gross_profit) ?? "字段缺失"}</strong>
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-foreground-secondary">
            <i className="h-2 w-2 rounded-full bg-violet-600" />
            净利 <strong className="text-foreground">{formatMoney(active.net_profit) ?? "字段缺失"}</strong>
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-foreground-secondary">
            <i className="h-2 w-2 rounded-full bg-amber-500" />
            广告费 <strong className="text-foreground">{formatMoney(active.ad_spend) ?? "字段缺失"}</strong>
          </span>
          <span
            className={
              active.loss_making_ad_warning
                ? "inline-flex items-center gap-1 rounded-full border border-danger-border bg-danger-soft px-2.5 py-0.5 font-semibold text-danger"
                : "inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-foreground-secondary"
            }
          >
            推广 / 保本 ROI{" "}
            <strong className={active.loss_making_ad_warning ? "text-danger" : "text-foreground"}>
              {formatRoi(active.ad_roi) ?? "缺失"} / {formatRoi(active.breakeven_roi) ?? "缺失"}
            </strong>
          </span>
        </div>
      )}
    </div>
  );
}
