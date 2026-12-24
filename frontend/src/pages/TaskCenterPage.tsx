import { Experience } from "@/components/operations/Experience";
import { TrialTasks } from "@/components/operations/TrialTasks";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowRight, CheckCheck, ChevronLeft, ChevronRight, CirclePause, ClipboardList,
  Clock3, Inbox, ListFilter, LoaderCircle, RefreshCw, Search,
} from "lucide-react";
import { ApiError, getStoredUser } from "@/api/client";
import type { SystemStatus } from "@/api/operations";
import { listTasks, type TaskFilter, type TaskSummary } from "@/api/taskCenter";
import { AppShell } from "@/components/layout/AppShell";
import { useInvestigationPanel } from "@/components/operations/InvestigationPanel";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const labels: Record<TaskFilter, string> = {
  all: "全部任务", attention: "待我处理", active: "执行中", stopped: "已停止",
  waiting_scope: "待选择范围", waiting_approval: "待审批", blocked: "需人工处理", paused: "已暂停",
  ready: "等待执行", running: "正在执行", waiting_review: "等待复查", completed: "复查完成",
  denied: "已拒绝", cancelled: "已取消",
};
const tabs = [
  ["all", ClipboardList], ["attention", Inbox], ["active", LoaderCircle],
  ["waiting_review", Clock3], ["completed", CheckCheck], ["stopped", CirclePause],
] as const;
const cases = { processing: "处理中", needs_data: "待补数", ignored: "已忽略", completed: "已完成" };
const tools: Record<string, string> = {
  orders: "核对经营订单", attribution: "核对广告归因", assess: "对比两期", review: "自动复查",
};
const nextAction: Partial<Record<TaskSummary["status"], string>> = {
  waiting_scope: "选择范围", waiting_approval: "去审批", blocked: "检查原因",
  paused: "查看暂停任务", completed: "查看复查结果", waiting_review: "查看观察进度",
};
const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});
const control = "h-9 min-w-0 rounded-lg border border-border bg-surface px-3 text-sm focus-visible:outline-offset-2";

function Observation({ task, asOf }: { task: TaskSummary; asOf: string }) {
  const start = Date.parse(task.date);
  const end = new Date(start + (task.days - 1) * 86400000).toISOString().slice(0, 10);
  // 告警日为首日。只计已过完的上海自然日，不能据此推断日报完整。
  const elapsed = Math.floor((Date.parse(asOf) + 8 * 3600000 - start) / 86400000);
  const days = Math.max(0, Math.min(task.days, elapsed));
  return (
    <div className="space-y-2 text-xs tabular-nums">
      <div className="flex flex-wrap justify-between gap-1">
        <span>观察期 · 第 {task.round} 轮</span>
        <span>{days} / {task.days} 天</span>
      </div>
      <div aria-hidden="true" className="h-1 overflow-hidden rounded-full bg-border-subtle">
        <div className="h-full rounded-full bg-foreground-secondary" style={{ width: `${100 * days / task.days}%` }} />
      </div>
      <p className="text-muted-foreground">{task.date} 至 {end}</p>
      {task.status === "waiting_review" && task.wake_at && (
        <p className="font-medium">{Date.parse(task.wake_at) <= Date.parse(asOf) ? "已到期，等待复查" :
          `下次复查 ${clock.format(new Date(task.wake_at))}`}</p>
      )}
    </div>
  );
}

function TaskRow({ task, asOf, open }: { task: TaskSummary; asOf: string; open: (id: number) => void }) {
  const closed = ["completed", "ignored"].includes(task.case_status);
  const action = closed && task.attention ? "查看并重开调查" :
    task.approval_expired ? "更新审批请求" : nextAction[task.status] ?? "查看详情";
  return (
    <li className="grid min-w-0 items-center gap-4 px-4 py-5 text-sm [overflow-wrap:anywhere] hover:bg-surface-hover/40 md:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.45fr)_12rem_8rem] xl:gap-7 xl:px-6">
      <div className="min-w-0 space-y-1.5">
        <h3 className="flex flex-wrap items-baseline gap-x-2 font-semibold">
          <span>{task.sku}</span>
          <span className="text-xs font-normal text-muted-foreground">调查 #{task.case_id}</span>
        </h3>
        <p className="text-xs text-foreground-secondary">{task.store} · {task.platform}</p>
        {task.account && <p className="text-xs text-muted-foreground">账户 {task.account} · 活动 {task.campaign}</p>}
        <p className="leading-5">{task.goal}</p>
      </div>
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className={cn("rounded-md px-2 py-1 font-medium", task.status === "blocked"
            ? "bg-danger-soft text-danger" : task.attention ? "bg-warning-soft text-warning" : "bg-surface-subtle")}>
            {task.approval_expired ? "审批请求过期" : labels[task.status]}
          </span>
          <span className="text-muted-foreground">已完成 {task.completed_steps}/4 步</span>
          {task.current_tool && !["denied", "cancelled"].includes(task.status) && <span>{tools[task.current_tool]}</span>}
        </div>
        {task.summary && <p className="line-clamp-3 text-sm leading-relaxed" title={task.summary}>{task.summary}</p>}
        {(!task.summary || task.status !== "completed") && <p className="text-xs leading-5 text-foreground-secondary">{task.message}</p>}
        <p className="text-xs text-muted-foreground">人工调查{cases[task.case_status]} · {clock.format(new Date(task.updated_at))} 更新</p>
      </div>
      <Observation task={task} asOf={asOf} />
      <Button size="sm" variant={task.attention ? "default" : "outline"} className="justify-self-end"
        aria-label={`${action}，调查 #${task.case_id}`} onClick={() => open(task.case_id)}>
        {action}<ArrowRight size={14} />
      </Button>
    </li>
  );
}

export default function TaskCenterPage({ status }: { status: SystemStatus }) {
  const [params, setParams] = useSearchParams();
  const { panel, openCase } = useInvestigationPanel(true);
  const filter = params.get("status") || "all";
  const filters = {
    status: Object.hasOwn(labels, filter) ? filter as TaskFilter : "all" as const,
    store: params.get("store") ?? "", q: params.get("q") ?? "",
    page: /^[1-9]\d{0,5}$/.test(params.get("page") ?? "") ? Number(params.get("page")) : 1,
  };
  const query = useQuery({
    queryKey: ["task-center", getStoredUser()?.username, filters],
    queryFn: ({ signal }) => listTasks(filters, signal),
    gcTime: 0,
    refetchOnWindowFocus: true,
    retry: false,
    refetchInterval: ({ state }) => state.error ? false : state.data?.counts.active ? 3000 : 15000,
  });
  const { refetch } = query;
  const data = query.isError ? undefined : query.data;
  const pages = data ? Math.ceil(data.total / data.page_size) : 0;
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (!value || (key === "status" && value === "all")) next.delete(key);
    else next.set(key, value);
    setParams(next);
  }
  const filtered = filters.status !== "all" || !!filters.q || !!filters.store || filters.page !== 1;
  return (
    <AppShell title="经营任务中心" status={status}>
      <div className="space-y-5">
        <TrialTasks />
        <Experience />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">我发起的任务</h1>
            <p className="mt-1 text-xs leading-5 text-muted-foreground">广告调查 · 仅查询和复查，未修改平台投放。时间按北京时间显示。</p>
          </div>
          <div className="flex items-center gap-3">
            {data && <span className="text-xs text-muted-foreground">自动更新 · {clock.format(new Date(data.as_of))}</span>}
            <Button size="sm" variant="outline" disabled={query.isFetching} onClick={() => void refetch()}>
              <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />刷新
            </Button>
          </div>
        </div>
        <div role="group" aria-label="任务分类" className="grid grid-cols-3 overflow-hidden rounded-xl border border-border-subtle bg-surface md:grid-cols-6">
          {tabs.map(([key, Icon]) => (
            <button key={key} type="button" aria-pressed={filters.status === key} onClick={() => update("status", key)}
              className="cursor-pointer border-b-2 border-transparent p-3 text-left hover:bg-surface-hover focus-visible:outline-offset-[-3px] aria-pressed:border-foreground aria-pressed:bg-surface-subtle xl:p-5">
              <span className="flex items-center gap-1.5 text-xs text-foreground-secondary">
                <Icon size={15} className={cn("hidden sm:block", key === "attention" && "text-warning")} />{labels[key]}
              </span>
              <span className="mt-1 block text-xl font-semibold tabular-nums xl:text-2xl">{data ? data.counts[key] ?? 0 : "—"}</span>
            </button>
          ))}
        </div>
        <div className="rounded-xl border border-border-subtle bg-surface">
          <div className="flex flex-wrap items-center gap-2 border-b border-border-subtle p-4 xl:px-6">
            <form key={filters.q} className="flex w-full min-w-0 items-center gap-2 md:w-auto md:flex-1"
              onSubmit={event => {
                event.preventDefault();
                update("q", String(new FormData(event.currentTarget).get("q") ?? "").trim());
              }}>
              <input className={cn(control, "flex-1 md:max-w-xs")} type="search" name="q" aria-label="搜索任务"
                placeholder="SKU、目标或调查编号" defaultValue={filters.q} maxLength={128} />
              <Button type="submit" variant="secondary"><Search size={15} />搜索</Button>
            </form>
            <select aria-label="筛选店铺" title={filters.store || "全部店铺"}
              className={cn(control, "w-full sm:w-auto sm:min-w-36 sm:max-w-48")} value={filters.store}
              onChange={e => update("store", e.target.value)}>
              <option value="">全部店铺</option>
              {filters.store && !data?.stores.includes(filters.store) && <option value={filters.store}>{filters.store}</option>}
              {data?.stores.map(store => <option key={store}>{store}</option>)}
            </select>
            <select aria-label="筛选任务状态" className={cn(control, "max-w-full flex-1 sm:flex-none")} value={filters.status}
              onChange={e => update("status", e.target.value)}>
              {Object.entries(labels).map(([key, name]) => <option key={key} value={key}>{name} {data?.counts[key] ?? ""}</option>)}
            </select>
            {filtered && <Button variant="ghost" size="sm" onClick={() => setParams({})}>清除筛选</Button>}
          </div>
          {query.isError ? (
            <div role="alert" className="space-y-3 p-8 text-center text-sm">
              <p>{query.error instanceof ApiError && [403, 404].includes(query.error.status)
                ? "暂无任务访问权限，请确认店铺授权。" : "任务加载失败，请检查筛选条件与网络。"}</p>
              <Button variant="outline" onClick={() => void refetch()}>重新加载</Button>
            </div>
          ) : !data ? <p role="status" className="p-10 text-center text-sm">正在加载任务…</p> : !data.items.length ? (
            <div className="space-y-3 px-4 py-12 text-center text-sm">
              <ListFilter className="mx-auto text-muted-foreground" />
              <p>{pages ? "任务数量已变化，本页暂无任务。" : filtered ? "没有符合条件的任务" : "暂无任务，可从运营总览的调查详情发起广告调查。"}</p>
              {pages ? <Button variant="outline" onClick={() => update("page", "")}>返回第一页</Button> :
                filtered ? <Button variant="outline" onClick={() => setParams({})}>查看全部任务</Button> :
                <Button asChild variant="outline"><Link to="/">前往运营总览</Link></Button>}
            </div>
          ) : (
            <>
              <ul className="divide-y divide-border-subtle">
                {data.items.map(task => <TaskRow key={task.case_id} task={task} asOf={data.as_of} open={openCase} />)}
              </ul>
              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border-subtle p-4 text-xs xl:px-6">
                <span className="mr-auto tabular-nums" role="status">共 {data.total} 项 · 第 {data.page} / {pages} 页</span>
                <Button size="sm" variant="outline" disabled={data.page <= 1} onClick={() => update("page", String(data.page - 1))}><ChevronLeft size={14} />上一页</Button>
                <Button size="sm" variant="outline" disabled={data.page >= pages} onClick={() => update("page", String(data.page + 1))}>下一页<ChevronRight size={14} /></Button>
              </div>
            </>
          )}
        </div>
      </div>
      {panel}
    </AppShell>
  );
}
