import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { ApiError, getStoredUser } from "@/api/client";
import { investigationsApi, type InvestigationStatus } from "@/api/investigations";
import { PlanPanel } from "./PlanPanel";
import { AdReview } from "./AdReview";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { formatNumber, formatPct } from "@/lib/utils";

export const ALERT_TYPE_LABELS: Record<string, string> = {
  stock: "库存不足",
  conversion: "转化率下滑",
  refund_rate: "退款率上升",
  sales_drop: "销量骤降",
  sales_declining_3d: "连续销量下滑",
};

const labels: Record<InvestigationStatus, string> = {
  processing: "处理中",
  needs_data: "待补数",
  completed: "已完成",
  ignored: "已忽略",
};

function time(value: string) {
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function reading(value: unknown, unit: unknown) {
  if (typeof value !== "number") return "原告警未提供";
  if (unit === "ratio") return formatPct(value);
  return formatNumber(value) + (unit === "days" ? " 天" : unit === "units" ? " 件" : "");
}

function errorMessage(error: Error) {
  if (!(error instanceof ApiError)) return "连接失败，请检查网络后重试。";
  if ([403, 404].includes(error.status)) return "记录不存在或你没有该店铺的调查权限。";
  return error.message;
}

export function useInvestigationPanel(adsEnabled: boolean) {
  const [params, setParams] = useSearchParams();
  const client = useQueryClient();
  const inCenter = useLocation().pathname === "/tasks";
  const target = params.get("investigation");
  const opener = useRef<HTMLElement | null>(null);
  function show(value: string | null) {
    if (!value && inCenter) void client.invalidateQueries({ queryKey: ["task-center"] });
    if (!target && document.activeElement instanceof HTMLElement) opener.current = document.activeElement;
    setParams((current) => {
      if (value) current.set("investigation", value);
      else current.delete("investigation");
      return current;
    }, { replace: true });
  }
  const create = useMutation({
    mutationFn: investigationsApi.create,
    onSuccess: (item) => show(String(item.id)),
  });

  return {
    openCase: (id: number) => show(String(id)),
    archive: <Button size="sm" variant="outline" onClick={() => show("all")}>调查档案</Button>,
    create,
    error: create.error && errorMessage(create.error),
    panel: (
      <Dialog open={Boolean(target)} onOpenChange={(open) => { if (!open) show(null); }}>
        <DialogContent onCloseAutoFocus={(event) => {
          if (opener.current?.isConnected) {
            event.preventDefault();
            opener.current.focus();
          }
        }} className="max-h-[90dvh] w-[94vw] max-w-3xl overflow-y-auto p-5 text-sm [overflow-wrap:anywhere] sm:p-7">
          <DialogHeader className="pr-7">
            <DialogTitle>{target === "all" ? "调查档案" : "调查详情"}</DialogTitle>
            <DialogDescription>
              {target === "all"
                ? "涵盖你有权限查看的所有日期和店铺，清空日报后仍可继续跟进。"
                : "调查进度独立于异常提醒，人工跟进和自动计划分别记录。"}
            </DialogDescription>
          </DialogHeader>
          {target && /^\d+$/.test(target) ? (
            <Detail adsEnabled={adsEnabled} key={target} id={Number(target)} back={() => show(inCenter ? null : "all")} />
          ) : target ? (
            <Archive select={(id) => show(String(id))} />
          ) : null}
        </DialogContent>
      </Dialog>
    ),
  };
}

function Failure({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-danger">
      <span>{errorMessage(error)}</span>
      <Button variant="outline" size="sm" onClick={retry}>重新加载</Button>
    </div>
  );
}

function Archive({ select }: { select: (id: number) => void }) {
  const [store, setStore] = useState("");
  const list = useQuery({
    queryKey: ["investigations", getStoredUser()?.username],
    queryFn: investigationsApi.list,
    gcTime: 0,
    retry: false,
  });
  if (list.isError) return <Failure error={list.error} retry={() => list.refetch()} />;
  if (!list.data) return <p role="status">正在加载调查…</p>;
  if (!list.data.length) return <p>暂无调查。可从「异常提醒与闭环跟进」发起调查。</p>;
  const stores = [...new Set(list.data.map((item) => item.store))];
  return (
    <>
      {stores.length > 1 && (
        <select aria-label="调查店铺" className="mb-3 max-w-full rounded-lg border border-border bg-surface p-2"
          value={store} onChange={(e) => setStore(e.target.value)}>
          <option value="">全部店铺</option>
          {stores.map((name) => <option key={name}>{name}</option>)}
        </select>
      )}
      <ul className="divide-y divide-border-subtle border-t border-border-subtle">
        {list.data.filter((item) => !store || store === item.store).map((item) => (
          <li key={item.id}>
            <button type="button" className="flex w-full cursor-pointer items-center justify-between gap-3 p-3 text-left hover:bg-surface-hover"
              onClick={() => select(item.id)}>
              <span>
                <span className="block font-medium">{item.store} · {item.sku}</span>
                <span className="text-xs text-muted-foreground">
                  {item.date} · {ALERT_TYPE_LABELS[item.alert_type] || item.alert_type} · 负责人 {item.owner}
                </span>
              </span>
              <span className="shrink-0 text-xs">{labels[item.status]} →</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Detail({ id, back, adsEnabled }: { id: number; back: () => void; adsEnabled: boolean }) {
  const inCenter = useLocation().pathname === "/tasks";
  const [review, setReview] = useState(false);
  const client = useQueryClient();
  const queryKey = ["investigation", getStoredUser()?.username, id];
  const detail = useQuery({
    queryKey,
    queryFn: () => investigationsApi.get(id),
    refetchInterval: inCenter ? 30_000 : false,
    refetchOnWindowFocus: inCenter,
    gcTime: 0,
    retry: false,
  });
  const task = detail.data;
  const change = useMutation({
    mutationFn: (status: InvestigationStatus) => investigationsApi.update(task!, status),
    onSuccess: (updated) => {
      client.setQueryData(queryKey, updated);
      void client.invalidateQueries({ queryKey: ["task-center"] });
    },
  });
  const error = detail.error || change.error;
  const backButton = <Button size="sm" variant="secondary" disabled={change.isPending} onClick={back}>
    {inCenter ? "← 返回任务中心" : "← 全部调查"}
  </Button>;
  if (error) return (
    <div className="space-y-4">
      {backButton}
      <Failure error={error} retry={() => { change.reset(); detail.refetch(); }} />
    </div>
  );
  if (!task) return <p role="status">正在加载调查…</p>;
  const evidence = task.evidence;
  const context = evidence.rule_context;
  const closed = task.status === "completed" || task.status === "ignored";
  return (
    <>
      {backButton}
      <h3 className="mt-4 text-base font-semibold">{task.store} · {task.sku}</h3>
      <div className="mb-5 text-muted-foreground">{task.date} · {ALERT_TYPE_LABELS[task.alert_type] || task.alert_type}</div>
      <div className="grid gap-6 border-y border-border-subtle py-5 sm:grid-cols-3">
        <section className="space-y-3 sm:col-span-2">
          <h4 className="font-semibold">首次调查依据 · {evidence.severity === "high" ? "高风险" : evidence.severity === "medium" ? "中风险" : evidence.severity}</h4>
          <p>{evidence.reason || "原告警未提供触发原因"}</p>
          <dl className="grid grid-cols-2 gap-3 rounded-lg bg-surface-subtle p-3 tabular-nums">
            <div><dt className="text-xs text-muted-foreground">当日值</dt><dd>{reading(context.observed, context.unit)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">{context.unit === "days" ? "安全阈值" : "基准值"}</dt><dd>{reading(context.baseline, context.unit)}</dd></div>
          </dl>
          <p className="text-xs text-muted-foreground">来源 {evidence.source === "alert_tasks" ? "日报告警" : evidence.source} #{evidence.source_id} · 采集于 {time(evidence.captured_at)}</p>
        </section>
        <section className="flex flex-col gap-2">
          <h4 className="font-semibold" aria-live="polite">{labels[task.status]} · 负责人 {task.owner}</h4>
          <Button size="sm" disabled={change.isPending} onClick={() => change.mutate(closed ? "processing" : "completed")}>
            {closed ? "重新开启" : "完成调查"}
          </Button>
          {!closed && (
            <>
              <Button size="sm" variant="outline" disabled={change.isPending}
                onClick={() => change.mutate(task.status === "processing" ? "needs_data" : "processing")}>
                {task.status === "processing" ? "标记待补数" : "继续处理"}
              </Button>
              <Button size="sm" variant="ghost" disabled={change.isPending} onClick={() => change.mutate("ignored")}>忽略调查</Button>
            </>
          )}
        </section>
      </div>
      {adsEnabled && <PlanPanel task={task} />}
      {adsEnabled && (
        <div className="mt-4 space-y-3">
          <Button size="sm" variant="outline" aria-expanded={review} onClick={() => setReview(!review)}>
            {review ? "收起归因复盘" : "查看归因复盘"}
          </Button>
          {review && <AdReview stores={[task.store]} sku={task.sku} investigationDay={task.date} />}
        </div>
      )}
      <h4 className="mt-5 font-semibold">跟进记录</h4>
      <ol className="mt-2 space-y-2 text-xs">
        {task.events.map((event) => (
          <li className="flex flex-wrap justify-between gap-1" key={event.version}>
            <span>{event.actor} · {event.version === 1 ? "发起调查" : labels[event.status]}</span>
            <time className="tabular-nums text-muted-foreground">{time(event.created_at)}</time>
          </li>
        ))}
      </ol>
    </>
  );
}
