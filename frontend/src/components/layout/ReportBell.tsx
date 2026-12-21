import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellOff, Check, X } from "lucide-react";
import {
  listInterventions, listReports, markRead, type BusinessEvent, type BusinessReport, type Intervention,
} from "@/api/businessReports";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";

const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short", hour12: false,
});
const eventKey = (row: BusinessEvent) => `${row.plan_id}/${row.version}`;
type Tab = "interventions" | "all" | "unread";
const polling = { gcTime: 0, refetchInterval: 15_000, refetchOnWindowFocus: true, retry: false };

function useInterventions(username: string, page: number) {
  return useQuery({
    ...polling,
    // 选择范围、重试或审批后复用任务中心的主动刷新。
    queryKey: ["task-center", username, "interventions", page],
    queryFn: ({ signal }) => listInterventions(page, 10, signal),
  });
}

function useReports(username: string, unread: boolean, page: number, size: number) {
  return useQuery({
    ...polling,
    queryKey: ["business-reports", username, unread, page, size],
    queryFn: ({ signal }) => listReports(unread, page, size, signal),
  });
}

// 路由切换会重建 AppShell。分开记录两类提醒的时间和标识，解决后列表露出的旧事项不再弹出。
const latest = new Map<string, { time: string; plan: number; version: number }>();

function useNotice(key: string, row: BusinessEvent | null | undefined, viewing: boolean) {
  const [notice, setNotice] = useState("");
  useEffect(() => {
    if (row === undefined) return;
    const previous = latest.get(key);
    const time = row?.created_at ?? "";
    const plan = row?.plan_id ?? 0;
    const version = row?.version ?? 0;
    // 与服务端的时间、计划编号、版本倒序一致，防止同一时刻的旧任务重新弹出。
    if (previous && (time < previous.time || (time === previous.time &&
      (plan < previous.plan || (plan === previous.plan && version <= previous.version))))) return;
    latest.set(key, { time, plan, version });
    if (previous && row && !viewing) setNotice(eventKey(row));
  }, [key, row, viewing]);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 15_000);
    return () => window.clearTimeout(timer);
  }, [notice]);
  return { show: row && notice === eventKey(row), close: () => setNotice("") };
}

function ReportList({ username, initial, total, unread, close }: {
  username: string; initial: Tab; total?: number; unread?: number; close: () => void;
}) {
  const [tab, setTab] = useState(initial);
  const [page, setPage] = useState(1);
  const interventions = tab === "interventions";
  const pending = useInterventions(username, interventions ? page : 1);
  const reports = useReports(username, tab === "unread", interventions ? 1 : page, interventions ? 1 : 10);
  const query = interventions ? pending : reports;
  const data = query.isSuccess ? query.data : null;
  const last = data && Math.max(1, Math.ceil(data.total / data.page_size));
  useEffect(() => {
    if (last && page > last) setPage(last);
  }, [last, page]);
  const client = useQueryClient();
  const read = useMutation({
    mutationFn: markRead,
    onSettled: () => client.invalidateQueries({ queryKey: ["business-reports", username] }),
  });
  const labels = {
    interventions: `待介入 ${total ?? "–"}`, all: "全部结果", unread: `未读 ${unread ?? "–"}`,
  };
  return (
    <DialogContent className="flex max-h-[90dvh] w-[94vw] max-w-xl flex-col p-4 sm:p-6">
      <DialogHeader>
        <DialogTitle>经营汇报</DialogTitle>
        <DialogDescription>{interventions
          ? "请进入调查处理，问题解决后提醒自动移除。"
          : "广告复查结果 · 标为已阅不会结束调查"}</DialogDescription>
      </DialogHeader>
      <div className="flex flex-wrap items-center gap-1 pb-3">
        {(["interventions", "all", "unread"] as const).map((value) => (
          <Button key={value} className="px-2" size="sm" variant={tab === value ? "default" : "ghost"}
            aria-pressed={tab === value} onClick={() => { setPage(1); setTab(value); }}>
            {labels[value]}
          </Button>
        ))}
        <Button className="ml-auto px-2" size="sm" variant="ghost" disabled={query.isFetching}
          onClick={() => query.refetch()}>刷新</Button>
      </div>
      {!interventions && read.isError && <p role="alert" className="pb-2 text-sm text-danger">未能确认已阅，请刷新后重试。</p>}
      <div key={`${tab}-${page}`} className="divide-y divide-border-subtle overflow-y-auto border-y border-border-subtle text-sm">
        {!data?.items.length && (
          <p role="status" className="py-10 text-center text-muted-foreground">
            {query.isError ? "无法获取提醒，请检查权限或刷新重试。" : !data ? "加载中…" :
              interventions ? "暂无待介入事项" : tab === "unread" ? "暂无未读汇报" : "暂无汇报，广告复查完成后将在此提醒。"}
          </p>
        )}
        {data?.items.map((row: BusinessReport | Intervention) => (
          <article key={eventKey(row)} className="space-y-2 py-4 pr-2 [overflow-wrap:anywhere]">
            <div className="flex flex-wrap items-center gap-2">
              {"read_at" in row && !row.read_at && <span className="rounded bg-primary px-1.5 py-0.5 text-xs text-primary-foreground">未读</span>}
              <h3 className="font-semibold">{row.store} · {row.sku}</h3>
              {"risk" in row && row.risk && <span className="text-xs font-medium text-warning">需关注</span>}
              <time className="ml-auto text-xs text-muted-foreground" dateTime={row.created_at}>
                {clock.format(new Date(row.created_at))}
              </time>
            </div>
            <p className="text-xs text-muted-foreground">
              {row.platform} · 调查 #{row.case_id} · 第 {row.round} 轮
              {"days" in row && ` · 观察 ${row.days} 天${row.current ? "" : " · 历史轮次"}`}
            </p>
            {"kind" in row ? <>
              <h4 className="font-medium text-warning">{row.title}</h4>
              <p className="leading-relaxed">{row.reason}</p>
              <Button asChild size="sm">
                <Link to={`/tasks?investigation=${row.case_id}`} onClick={close}>{row.action}</Link>
              </Button>
            </> : <>
              <p className="leading-relaxed">{row.summary}</p>
              <p className="text-foreground-secondary">{row.recommendation}</p>
              <div className="flex items-center justify-between">
                <Button asChild size="sm" variant="outline">
                  <Link to={`/tasks?investigation=${row.case_id}`} onClick={close}>查看调查</Link>
                </Button>
                {row.read_at ? <span className="text-xs text-muted-foreground">已阅</span> :
                  <Button variant="ghost" size="sm" disabled={read.isPending} onClick={() => read.mutate(row)}>
                    <Check size={14} />标为已阅
                  </Button>}
              </div>
            </>}
          </article>
        ))}
      </div>
      {last && last > 1 && (
        <div className="flex items-center justify-between pt-3 text-xs">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</Button>
          第 {page} / {last} 页
          <Button size="sm" variant="outline" disabled={page >= last} onClick={() => setPage(page + 1)}>下一页</Button>
        </div>
      )}
    </DialogContent>
  );
}

export function ReportBell({ username }: { username: string }) {
  const [open, setOpen] = useState<Tab | null>(null);
  const reports = useReports(username, false, 1, 1);
  const pending = useInterventions(username, 1);
  const unread = reports.isSuccess ? reports.data.unread : undefined;
  const total = pending.isSuccess ? pending.data.total : undefined;
  const report = reports.isSuccess ? reports.data.items[0] ?? null : undefined;
  const task = pending.isSuccess ? pending.data.items[0] ?? null : undefined;
  const result = useNotice(`results:${username}`, report, !!open);
  const intervention = useNotice(`tasks:${username}`, task, !!open);
  function toggle(tab: Tab | null) {
    intervention.close();
    result.close();
    setOpen(tab);
  }
  const label = `经营汇报，未读 ${unread ?? "未知"} 条，待介入 ${total ?? "未知"} 项`;
  const notices = [
    intervention.show && task && { tab: "interventions" as const, row: task, title: task.title,
      text: task.reason, action: "查看待介入事项", close: intervention.close },
    result.show && report && !report.read_at && { tab: "all" as const, row: report, title: "广告复查完成",
      text: report.summary, action: "查看经营汇报", close: result.close },
  ];
  return (
    <Dialog open={!!open} onOpenChange={value => toggle(value ? total ? "interventions" : "all" : null)}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={label} title={label} className="relative shrink-0">
          {reports.isError || pending.isError ? <BellOff size={18} /> : <Bell size={18} />}
          {!!total && (
            <span className="absolute -left-2 -bottom-1 min-w-4 rounded-full bg-warning px-1 text-[11px] font-semibold text-white dark:text-black">
              !{total > 99 ? "99+" : total}
            </span>
          )}
          {!!unread && (
            <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-primary px-1 text-[11px] tabular-nums text-primary-foreground">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </Button>
      </DialogTrigger>
      {open && <ReportList username={username} initial={open} unread={unread} total={total} close={() => toggle(null)} />}
      {!open && notices.some(Boolean) && createPortal(
        <aside role="status" className="no-print fixed top-20 right-4 z-30 grid max-h-[70dvh] w-[min(23rem,90vw)] gap-2 overflow-y-auto">
          {notices.map(item => item && (
            <div key={item.tab} className="flex items-start rounded-xl border border-border bg-surface p-3 text-sm text-foreground shadow-lg">
              <button className="min-w-0 flex-1 space-y-1 text-left [overflow-wrap:anywhere]" onClick={() => toggle(item.tab)}>
                <strong>{item.title} · {item.row.store} · {item.row.sku}</strong>
                <span className="line-clamp-2">{item.text}</span>
                <span className="block text-xs underline">{item.action}</span>
              </button>
              <Button size="icon" variant="ghost" aria-label={`关闭${item.title}提醒`} onClick={item.close}><X size={16} /></Button>
            </div>
          ))}
        </aside>, document.body,
      )}
    </Dialog>
  );
}
