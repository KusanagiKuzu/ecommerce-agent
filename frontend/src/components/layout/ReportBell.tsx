import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellOff, Check, X } from "lucide-react";
import { listReports, markRead, type BusinessReport } from "@/api/businessReports";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";

const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short", hour12: false,
});
const reportKey = (row: BusinessReport) => `${row.plan_id}/${row.version}`;
// 路由切换会重建 AppShell。仅在本页内保存最近结果的时间与标识，不缓存业务内容。
const latest = new Map<string, { time: number; id: string }>();

function useReports(username: string, unread: boolean, page: number, size: number) {
  return useQuery({
    queryKey: ["business-reports", username, unread, page, size],
    queryFn: ({ signal }) => listReports(unread, page, size, signal),
    gcTime: 0,
    refetchInterval: 15_000,
    refetchOnWindowFocus: true,
    retry: false,
  });
}

function ReportList({ username, close }: { username: string; close: () => void }) {
  const [unread, setUnread] = useState(false);
  const [page, setPage] = useState(1);
  const query = useReports(username, unread, page, 10);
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

  return (
    <DialogContent className="flex max-h-[90dvh] w-[94vw] max-w-xl flex-col p-4 sm:p-6">
      <DialogHeader>
        <DialogTitle>经营汇报</DialogTitle>
        <DialogDescription>广告复查结果 · 标为已阅不会结束调查</DialogDescription>
      </DialogHeader>
      <div className="flex items-center gap-2 pb-3">
        {[false, true].map((filter) => (
          <Button key={String(filter)} size="sm" variant={unread === filter ? "default" : "ghost"}
            aria-pressed={unread === filter} onClick={() => { setPage(1); setUnread(filter); }}>
            {filter ? `未读${data ? " " + data.unread : ""}` : "全部"}
          </Button>
        ))}
        <Button className="ml-auto" size="sm" variant="ghost" disabled={query.isFetching}
          onClick={() => query.refetch()}>刷新</Button>
      </div>
      {read.isError && <p role="alert" className="pb-2 text-sm text-danger">未能确认已阅，请刷新后重试。</p>}
      <div key={`${unread}-${page}`} className="divide-y divide-border-subtle overflow-y-auto border-y border-border-subtle text-sm">
        {!data?.items.length && (
          <p role="status" className="py-10 text-center text-muted-foreground">
            {query.isError ? "无法获取汇报，请检查权限或刷新重试。" : !data ? "加载中…" :
              unread ? "暂无未读汇报" : "暂无汇报，广告复查完成后将在此提醒。"}
          </p>
        )}
        {data?.items.map((row) => (
          <article key={reportKey(row)} className="space-y-2 py-4 pr-2 [overflow-wrap:anywhere]">
            <div className="flex flex-wrap items-center gap-2">
              {!row.read_at && <span className="rounded bg-primary px-1.5 py-0.5 text-xs text-primary-foreground">未读</span>}
              <h3 className="font-semibold">{row.store} · {row.sku}</h3>
              {row.risk && <span className="text-xs font-medium text-warning">需关注</span>}
              <time className="ml-auto text-xs text-muted-foreground" dateTime={row.created_at}>
                {clock.format(new Date(row.created_at))}
              </time>
            </div>
            <p className="text-xs text-muted-foreground">
              {row.platform} · 调查 #{row.case_id} · 第 {row.round} 轮 · 观察 {row.days} 天{!row.current && " · 历史轮次"}
            </p>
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
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const query = useReports(username, false, 1, 1);
  const data = query.isSuccess ? query.data : null;
  const row = data?.items[0];
  useEffect(() => {
    if (!data) return;
    const previous = latest.get(username);
    const time = row ? Date.parse(row.created_at) : 0;
    const id = row ? reportKey(row) : "";
    if (!previous || time >= previous.time) {
      latest.set(username, { time, id });
      if (previous && previous.id !== id && row && !row.read_at && !open) setNotice(id);
    }
  }, [data, username, row, open]);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 15_000);
    return () => window.clearTimeout(timer);
  }, [notice]);
  function toggle(value: boolean) {
    setNotice("");
    setOpen(value);
  }
  const label = query.isError ? "经营汇报暂不可用" : `经营汇报${data ? `，未读 ${data.unread} 条` : ""}`;
  return (
    <Dialog open={open} onOpenChange={toggle}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={label} title={label} className="relative shrink-0">
          {query.isError ? <BellOff size={18} /> : <Bell size={18} />}
          {!!data?.unread && (
            <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-primary px-1 text-[11px] tabular-nums text-primary-foreground">
              {data.unread > 99 ? "99+" : data.unread}
            </span>
          )}
        </Button>
      </DialogTrigger>
      {open && <ReportList username={username} close={() => toggle(false)} />}
      {row && !row.read_at && notice === reportKey(row) && createPortal(
        <aside role="status" className="no-print fixed top-20 right-4 z-30 flex w-[min(23rem,90vw)] items-start rounded-xl border border-border bg-surface p-3 text-sm text-foreground shadow-lg">
          <button className="min-w-0 flex-1 space-y-1 text-left [overflow-wrap:anywhere]" onClick={() => toggle(true)}>
            <strong>广告复查完成 · {row.store} · {row.sku}</strong>
            <span className="line-clamp-2">{row.summary}</span>
            <span className="block text-xs underline">查看经营汇报</span>
          </button>
          <Button size="icon" variant="ghost" aria-label="关闭提醒" onClick={() => setNotice("")}><X size={16} /></Button>
        </aside>, document.body,
      )}
    </Dialog>
  );
}
