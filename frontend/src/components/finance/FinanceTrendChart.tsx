import * as React from "react";
import * as echarts from "echarts";
import type { FinanceDailyPoint } from "@/api/operations";
import { formatMoney, formatRoi } from "@/lib/utils";

export type ChartFocusSeries = "all" | "sales" | "gross" | "net" | "ad";

interface FinanceTrendChartProps {
  daily: FinanceDailyPoint[];
  focusSeries: ChartFocusSeries;
  onActiveIndexChange?: (index: number) => void;
}

export function FinanceTrendChart({
  daily,
  focusSeries,
  onActiveIndexChange,
}: FinanceTrendChartProps) {
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const onActiveIndexChangeRef = React.useRef(onActiveIndexChange);
  onActiveIndexChangeRef.current = onActiveIndexChange;

  React.useEffect(() => {
    const el = containerRef.current;
    if (!el || daily.length === 0) return;

    const chart = echarts.init(el);

    const render = () => {
      const styles = getComputedStyle(document.documentElement);
      const isDark = document.documentElement.classList.contains("dark");
      const muted = styles.getPropertyValue("--muted-foreground").trim() || "#71717a";
      const gridLine = isDark ? "#1c1e26" : "#f1f1f4";
      const surface = styles.getPropertyValue("--canvas").trim() || "#ffffff";

      const dates = daily.map((d) => d.date.slice(5));
      const sales = daily.map((d) => d.sales);
      const gross = daily.map((d) => d.gross_profit);
      const net = daily.map((d) => d.net_profit);
      const ad = daily.map((d) => d.ad_spend);

      const show = (key: ChartFocusSeries) =>
        focusSeries === "all" || focusSeries === key;

      const series: echarts.SeriesOption[] = [];

      if (show("sales")) {
        series.push({
          name: "销售额",
          type: focusSeries === "sales" ? "line" : "bar",
          smooth: focusSeries === "sales" ? 0.25 : undefined,
          barMaxWidth: 26,
          symbol: "circle",
          symbolSize: 6,
          lineStyle:
            focusSeries === "sales"
              ? { width: 2, color: isDark ? "#818cf8" : "#4f46e5" }
              : undefined,
          areaStyle:
            focusSeries === "sales"
              ? {
                  color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: isDark ? "rgba(129,140,248,0.22)" : "rgba(79,70,229,0.14)" },
                    { offset: 1, color: "rgba(79,70,229,0.0)" },
                  ]),
                }
              : undefined,
          itemStyle:
            focusSeries === "sales"
              ? { color: isDark ? "#818cf8" : "#4f46e5", borderColor: surface, borderWidth: 1.5 }
              : {
                  color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: isDark ? "rgba(129,140,248,0.35)" : "rgba(79,70,229,0.18)" },
                    { offset: 1, color: isDark ? "rgba(129,140,248,0.08)" : "rgba(79,70,229,0.04)" },
                  ]),
                  borderColor: isDark ? "rgba(129,140,248,0.5)" : "rgba(79,70,229,0.28)",
                  borderWidth: 1,
                  borderRadius: [4, 4, 0, 0],
                },
          data: sales,
        });
      }

      if (show("gross")) {
        series.push({
          name: "毛利",
          type: "line",
          smooth: 0.2,
          symbol: "circle",
          symbolSize: 6,
          connectNulls: false,
          lineStyle: { width: 2, color: "#059669" },
          itemStyle: { color: "#059669", borderColor: surface, borderWidth: 1.5 },
          data: gross,
        });
      }

      if (show("net")) {
        series.push({
          name: "净利",
          type: "line",
          smooth: 0.2,
          symbol: "circle",
          symbolSize: 6,
          connectNulls: false,
          lineStyle: { width: 2, color: isDark ? "#a78bfa" : "#6366f1" },
          itemStyle: { color: isDark ? "#a78bfa" : "#6366f1", borderColor: surface, borderWidth: 1.5 },
          data: net,
        });
      }

      if (show("ad")) {
        series.push({
          name: "广告费",
          type: "line",
          smooth: 0.2,
          symbol: "circle",
          symbolSize: 6,
          connectNulls: false,
          lineStyle: { width: 2, color: "#d97706" },
          itemStyle: { color: "#d97706", borderColor: surface, borderWidth: 1.5 },
          data: ad,
        });
      }

      chart.setOption(
        {
          animationDuration: 260,
          grid: { left: 58, right: 14, top: 16, bottom: 28 },
          tooltip: {
            trigger: "axis",
            backgroundColor: "#18181b",
            borderColor: "#27272a",
            borderWidth: 1,
            padding: [12, 14],
            textStyle: { color: "#fafafa", fontSize: 14 },
            axisPointer: {
              type: "line",
              lineStyle: { color: isDark ? "#3f3f46" : "#d4d4d8", width: 1, type: "dashed" },
            },
            formatter: (params: unknown) => {
              const list = Array.isArray(params) ? params : [];
              if (!list.length) return "";
              const idx = (list[0] as { dataIndex?: number }).dataIndex ?? 0;
              const point = daily[idx];
              if (!point) return "";
              const row = (color: string, label: string, val: string) =>
                `<div style="display:flex;align-items:center;justify-content:space-between;gap:18px;margin-top:4px">
                  <span style="display:inline-flex;align-items:center;gap:6px;color:#a1a1aa">
                    <i style="width:6px;height:6px;border-radius:99px;background:${color};display:inline-block"></i>${label}
                  </span>
                  <span style="font-weight:600;font-variant-numeric:tabular-nums;color:#fafafa">${val}</span>
                </div>`;
              const roiStr =
                point.ad_roi != null || point.breakeven_roi != null
                  ? `${formatRoi(point.ad_roi) ?? "缺失"} / ${formatRoi(point.breakeven_roi) ?? "缺失"}`
                  : "字段缺失";
              return `
                <div style="min-width:210px">
                  <div style="font-size:13px;color:#a1a1aa;margin-bottom:6px;font-variant-numeric:tabular-nums">${point.date}</div>
                  ${row("#818cf8", "销售额", formatMoney(point.sales) ?? "字段缺失")}
                  ${row("#10b981", "毛利", formatMoney(point.gross_profit) ?? "字段缺失")}
                  ${row("#a78bfa", "净利", formatMoney(point.net_profit) ?? "字段缺失")}
                  ${row("#f59e0b", "广告费", formatMoney(point.ad_spend) ?? "字段缺失")}
                  <div style="margin-top:6px;padding-top:6px;border-top:1px solid #27272a;display:flex;justify-content:space-between;gap:12px;font-size:13px">
                    <span style="color:#a1a1aa">推广 / 保本 ROI</span>
                    <span style="font-weight:600;font-variant-numeric:tabular-nums">${roiStr}</span>
                  </div>
                </div>
              `;
            },
          },
          xAxis: {
            type: "category",
            data: dates,
            axisLine: { lineStyle: { color: gridLine } },
            axisTick: { show: false },
            axisLabel: { color: muted, fontSize: 13, margin: 10 },
          },
          yAxis: {
            type: "value",
            splitNumber: 4,
            splitLine: { lineStyle: { color: gridLine, type: "solid" } },
            axisLabel: {
              color: muted,
              fontSize: 13,
              formatter: (v: number) => {
                if (v === 0) return "¥0";
                if (Math.abs(v) >= 10000) return `¥${(v / 10000).toFixed(1)}w`;
                if (Math.abs(v) >= 1000) return `¥${(v / 1000).toFixed(1)}k`;
                return `¥${v}`;
              },
            },
          },
          series,
        },
        true,
      );
    };

    render();

    chart.on("mouseover", (params: { dataIndex?: number }) => {
      if (typeof params.dataIndex === "number") {
        onActiveIndexChangeRef.current?.(params.dataIndex);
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
    };
  }, [daily, focusSeries]);

  if (daily.length === 0) {
    return (
      <div className="flex h-[240px] items-center justify-center rounded-lg border border-dashed border-border text-xs text-muted-foreground">
        暂无近 30 天财务趋势数据，导入经营表后自动生成。
      </div>
    );
  }

  return <div ref={containerRef} className="h-[272px] w-full" />;
}
