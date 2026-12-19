import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { adReportsApi, type AdPeriod, type AdScope } from "@/api/adReports";
import { getStoredUser } from "@/api/client";
import { Button } from "@/components/ui/button";

const field = "min-w-0 max-w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm";
const metrics = [
  ["acos", "广告 ACOS", "花费 / 归因销售额"],
  ["cpc", "点击成本", "花费 / 点击"],
  ["conversion", "订单转化率", "归因订单 / 点击"],
  ["aov", "客单价", "归因销售额 / 归因订单"],
] as const;

function Metric({ period, name, currency }: {
  period: AdPeriod; name: keyof AdPeriod["metrics"]; currency: string;
}) {
  const { value, reason, numerator, denominator } = period.metrics[name];
  const missing = period.missing_days.length > 0;
  const ratio = name === "acos" || name === "conversion";
  return (
    <td className="p-2 text-right">
      <strong>
        {missing || value === null ? "—" : ratio
          ? Number(value).toLocaleString("zh-CN", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 })
          : `${currency} ${value}`}
      </strong>
      <div className="mt-1 text-xs text-muted-foreground">
        {missing ? "报表缺日" : <>{numerator} / {denominator}{reason && <div>{reason}</div>}</>}
      </div>
    </td>
  );
}

export function Comparison({ previous, current, currency, snapshot = false }: {
  previous: AdPeriod; current: AdPeriod; currency: string; snapshot?: boolean;
}) {
  const periods = [previous, current];
  return (
    <section className="space-y-3 tabular-nums">
      <table className="w-full table-fixed text-sm">
        <caption className="pb-2 text-left text-xs text-muted-foreground">
          {snapshot ? "两期显示本次采纳的版本。" : "两期均使用最新修订。"}金额单位为 {currency}，广告 ACOS 以归因销售额为分母。
        </caption>
        <thead className="bg-surface-subtle">
          <tr>
            <th className="p-2 text-left">归因指标</th>
            {periods.map((period, i) => (
              <th key={period.start} className="p-2 text-right">
                {i ? "本期" : "上期"}
                {!!period.pending_days.length && <span className="ml-1 text-warning">暂估</span>}
                <div className="text-xs font-normal text-muted-foreground">
                  {period.start}{period.end !== period.start && ` 至 ${period.end}`}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border-subtle">
          {metrics.map(([name, label, formula]) => (
            <tr key={name}>
              <th className="p-2 text-left font-medium">
                {label}
                <div className="mt-1 text-xs font-normal text-muted-foreground">{formula}</div>
              </th>
              {periods.map((period) => <Metric key={period.start} period={period} name={name} currency={currency} />)}
            </tr>
          ))}
        </tbody>
      </table>
      {periods.map((period, i) => (
        <div key={period.start} className="space-y-1 text-xs leading-5">
          {!!period.missing_days.length && (
            <p className="text-warning">{i ? "本期" : "上期"}缺少 {period.missing_days.join("、")} 的报表，无法计算。</p>
          )}
          {!!period.pending_days.length && (
            <p className="text-warning">{i ? "本期" : "上期"}归因窗口未满，数据仍可能变化。涉及 {period.pending_days.join("、")}。</p>
          )}
          {!!period.sources.length && (
            <details>
              <summary className="cursor-pointer">{i ? "本期" : "上期"}来源 · {period.sources.length} 天</summary>
              {period.sources.map((row) => (
                <p key={row.day} className="border-t border-border-subtle py-1">
                  {row.day} · v{row.revision} · 截至 {row.as_of} · 批次 {row.batch_id} 第 {row.line} 行
                </p>
              ))}
            </details>
          )}
        </div>
      ))}
    </section>
  );
}

function PeriodForm({ scope, sku, day }: { scope: AdScope; sku?: string; day?: string }) {
  const [start, setStart] = useState(day ?? scope.last_day);
  const [end, setEnd] = useState(day ?? scope.last_day);
  const [range, setRange] = useState({ start, end });
  const changed = start !== range.start || end !== range.end;
  const invalid = !start || !end || start > end || Date.parse(end) - Date.parse(start) >= 90 * 86400000;
  const review = useQuery({
    queryKey: ["ad-review", getStoredUser()?.username, scope, range, sku],
    queryFn: () => adReportsApi.review(scope, range.start, range.end, sku),
    gcTime: 0,
    retry: false,
  });
  return (
    <>
      <p className="text-xs leading-5 text-muted-foreground">
        {scope.platform} · {scope.account} · {scope.site} · {scope.timezone} · {scope.currency} · {scope.campaign} · {scope.ad_type}
        {" · "}{scope.level} / {scope.object_id} · 归因 {scope.window_days} 天
        <br />报表覆盖 {scope.first_day} 至 {scope.last_day}，对比所选日期之前的等长区间。
      </p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
        event.preventDefault();
        if (!invalid) {
          if (changed) setRange({ start, end });
          else review.refetch();
        }
      }}>
        <label className="grid gap-1 text-xs">开始日期
          <input required className={field} type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs">结束日期
          <input required className={field} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        <Button type="submit" disabled={invalid || review.isFetching}>{changed ? "对比两期" : "刷新复盘"}</Button>
      </form>
      {invalid && <p role="alert">请选择连续 1 至 90 天，开始日期不能晚于结束日期。</p>}
      {!changed && (review.isFetching ? <p role="status">正在核对报表…</p>
        : review.error ? <p role="alert" className="text-danger">{review.error.message}</p>
        : review.data && <Comparison {...review.data} currency={scope.currency} />)}
    </>
  );
}

export function AdReview({ stores, initial, sku, investigationDay }: {
  stores: string[]; initial?: string; sku?: string; investigationDay?: string;
}) {
  const [store, setStore] = useState(initial || stores[0]);
  const [selection, setSelection] = useState("");
  const query = useQuery({
    queryKey: ["ad-scopes", getStoredUser()?.username, store, sku],
    queryFn: () => adReportsApi.scopes(store, sku),
    gcTime: 0,
    retry: false,
  });
  const scopes = (query.data ?? []).filter((row) => row.store === store &&
    (sku === undefined || (row.level === "product" && row.object_id === sku)));
  const selected = selection ? scopes.find(row => JSON.stringify(row) === selection) : scopes[0];
  return (
    <section className="space-y-3 text-sm [overflow-wrap:anywhere]">
      {sku !== undefined ? (
        <p>仅查看 {store} · {sku} 的商品级模拟广告报表。默认对比告警日 {investigationDay} 与前一天。</p>
      ) : (
        <label className="flex items-center gap-2">
          店铺
          <select className={field} value={store} onChange={(e) => { setStore(e.target.value); setSelection(""); }}>
            {stores.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
      )}
      {query.error ? (
        <div role="alert" className="text-danger">
          {query.error.message}
          <Button size="sm" variant="outline" onClick={() => query.refetch()}>重试</Button>
        </div>
      ) : query.isPending ? <p role="status">正在查找报表…</p> : !selected && selection ? (
        <Button onClick={() => setSelection("")}>报表范围已变化，重新选择</Button>
      ) : selected ? (
        <>
          <label className="grid gap-1 text-xs">统计范围
            <select className={field} value={JSON.stringify(selected)} onChange={(e) => setSelection(e.target.value)}>
              {scopes.map((row, i) => (
                <option key={i} value={JSON.stringify(row)}>
                  {row.account} · {row.site} · {row.campaign} · {row.ad_type} · {row.level} / {row.object_id} · {row.window_days} 天 · {row.currency}
                </option>
              ))}
            </select>
          </label>
          <PeriodForm key={JSON.stringify(selected)} scope={selected} sku={sku} day={investigationDay} />
        </>
      ) : <p>{sku !== undefined
        ? "该店铺暂无与此 SKU 匹配的商品级广告报表，活动汇总无法用于单品复盘。"
        : "该店铺暂无广告报表，请先导入模拟 CSV。"}</p>}
    </section>
  );
}
