export const metrics = ["月销量", "月销售额", "平均成交价"] as const;
export type Metric = typeof metrics[number];

type Market = {
  platform: string;
  platform_label: string;
  indicator: string;
  sample_count: number;
  avg_price: number | null;
  monthly_sales: number | null;
  sample_sales: number | null;
  gmv: number | null;
  asp?: number | null;
  progress: number;
  status: string;
};

function marketValues(row: Market) {
  const money = (n: number) => "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return {
    "月销量": row.monthly_sales?.toLocaleString("zh-CN"),
    "月销售额": row.gmv != null ? money(row.gmv) : undefined,
    "平均成交价": row.asp != null ? money(row.asp) : undefined,
    "样本均价": row.asp == null && row.avg_price != null ? money(row.avg_price) : undefined,
    "样本销量": row.sample_sales?.toLocaleString("zh-CN"),
    "样本数": row.sample_count != null ? row.sample_count.toLocaleString("zh-CN") + " 款" : undefined,
  };
}

export function MarketTrendCard({ data, busy, onMetric }: {
  data: Record<string, unknown>;
  busy: boolean;
  onMetric: (value: Metric) => void;
}) {
  const rows = (data.markets as Market[] | undefined) ?? [];
  return (
    <div className="space-y-5">
      <div role="group" aria-label="排名指标" className="inline-flex flex-wrap gap-1 rounded-md bg-[#EFEDE7] p-1">
        {metrics.map(metric => (
          <button key={metric} type="button" disabled={busy} aria-pressed={data.metric === metric}
            onClick={() => onMetric(metric)}
            className="rounded-md px-2 py-1.5 text-xs text-[#5C5B56] transition-colors hover:text-[#161614] aria-pressed:bg-[#0F5C43] aria-pressed:text-white">
            {metric}
          </button>
        ))}
      </div>
      {rows.map(row => {
        const leading = row.platform === data.top_platform;
        const values = marketValues(row);
        const current = values[row.indicator as keyof typeof values];
        return (
          <div key={row.platform} className="space-y-2 tabular-nums">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{row.platform_label}</span>
              {leading && <span className="rounded bg-[#EBF4F0] px-1.5 py-0.5 text-[11px] text-[#0F5C43]">当前领先</span>}
              <div className="ml-auto text-right">
                <span className="mr-2 text-xs text-[#5C5B56]">{row.indicator}</span>
                <strong className="text-lg font-semibold">{current ?? "暂无数据"}</strong>
              </div>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-[#F8F7F4]">
              <div className={`h-full rounded-full transition-[width] duration-300 ease-out ${leading ? "bg-[#0F5C43]" : "bg-[#D5D2C9]"}`}
                style={{ width: row.progress + "%" }} />
            </div>
            <div className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-xs text-[#5C5B56]">
              <span className="mr-auto">{row.status}</span>
              {Object.entries(values).map(([label, value]) => label !== row.indicator && value != null &&
                <span key={label}>{label} {value}</span>)}
            </div>
          </div>
        );
      })}
      {typeof data.proxy_note === "string" && (
        <p className="text-xs leading-relaxed text-[#5C5B56]">{data.proxy_note}</p>
      )}
    </div>
  );
}
