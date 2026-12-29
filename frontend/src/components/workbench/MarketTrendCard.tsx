import { motion } from "motion/react";
import { WB_EASE } from "./WorkbenchMotion";
import { WorkbenchNumber } from "./WorkbenchNumber";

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

const money = { prefix: "¥", format: { minimumFractionDigits: 2, maximumFractionDigits: 2 } };
const rankingTransition = { duration: 0.28, ease: WB_EASE };

function marketValues(row: Market) {
  return {
    "月销量": { value: row.monthly_sales },
    "月销售额": { value: row.gmv, ...money },
    "平均成交价": { value: row.asp, ...money },
    "样本均价": { value: row.asp == null ? row.avg_price : null, ...money },
    "样本销量": { value: row.sample_sales },
    "样本数": { value: row.sample_count, suffix: " 款" },
  };
}

export function MarketTrendCard({ data, busy, onMetric, blockId, isArchive }: {
  blockId: string;
  isArchive: boolean;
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
            className="relative rounded-md px-2 py-1.5 text-xs text-[#5C5B56] transition-colors hover:text-[#161614] aria-pressed:text-white">
            {data.metric === metric && (
              <motion.span layoutId={`metric-pill-${blockId}`} transition={{ duration: 0.22, ease: WB_EASE }}
                className="absolute inset-0 rounded-md bg-[#0F5C43]" />
            )}
            <span className="relative">{metric}</span>
          </button>
        ))}
      </div>
      {rows.map(row => {
        const leading = row.platform === data.top_platform;
        const values = marketValues(row);
        const basis = row.indicator;
        const current = values[basis as keyof typeof values];
        return (
          <motion.div key={row.platform} layout="position" transition={rankingTransition} className="space-y-2 tabular-nums">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{row.platform_label}</span>
              {leading && <span className="rounded bg-[#EBF4F0] px-1.5 py-0.5 text-[11px] text-[#0F5C43]">当前领先</span>}
              <div className="ml-auto text-right">
                <span className="mr-2 text-xs text-[#5C5B56]">{row.indicator}</span>
                <strong className="text-lg font-semibold">
                  <WorkbenchNumber {...current} value={current?.value} animate={!isArchive}
                    unitKey={`${row.platform}-${data.metric}-${basis}`} />
                </strong>
              </div>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-[#F8F7F4]">
              <motion.div initial={false} animate={{ scaleX: row.progress / 100 }} transition={rankingTransition}
                className={`h-full origin-left rounded-full ${leading ? "bg-[#0F5C43]" : "bg-[#D5D2C9]"}`} />
            </div>
            <div className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-xs text-[#5C5B56]">
              <span className="mr-auto">{row.status}</span>
              {Object.entries(values).map(([label, value]) => label !== row.indicator && value.value != null &&
                <span key={label}>{label} <WorkbenchNumber {...value} animate={false} /></span>)}
            </div>
          </motion.div>
        );
      })}
      {typeof data.proxy_note === "string" && (
        <p className="text-xs leading-relaxed text-[#5C5B56]">{data.proxy_note}</p>
      )}
    </div>
  );
}
