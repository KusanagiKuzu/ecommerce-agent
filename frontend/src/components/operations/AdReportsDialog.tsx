import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { adReportsApi, type AdReportRow } from "@/api/adReports";
import { ApiError, getStoredUser } from "@/api/client";
import { AdReview } from "./AdReview";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";

const actions = { new: "新增", revision: "修订", duplicate: "重复", stale: "过期" };

function ReportRows({ rows, history = false }: { rows: AdReportRow[]; history?: boolean }) {
  if (!rows.length) return <p className="py-5 text-muted-foreground">暂无报表记录。</p>;
  return (
    <div tabIndex={0} role="region" aria-label="广告报表明细"
      className="max-h-[45dvh] overflow-auto rounded-lg border border-border-subtle">
      <table className="w-full whitespace-nowrap text-left text-xs leading-5 tabular-nums">
        <thead className="sticky top-0 bg-surface text-muted-foreground shadow-sm">
          <tr className="[&>th]:px-3 [&>th]:py-2 [&>th]:font-medium">
            <th>{history ? "版本" : "原行 / 变更"}</th>
            <th>经营日 / 时区</th>
            <th>账户 / 站点</th>
            <th>活动 / 层级与对象</th>
            <th>广告 / 归因窗口</th>
            <th className="text-right">花费 / 归因销售额</th>
            <th className="text-right">点击 / 订单</th>
            <th>数据截至</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-subtle">
          {rows.map((row, i) => (
            <tr key={i} className="hover:bg-surface-hover [&>td]:p-3">
              <td>
                {history ? (row.current ? "当前" : "历史") : `行 ${row.line} · ${actions[row.action]}`}
                <div className="text-muted-foreground">v{row.revision}</div>
              </td>
              <td>{row.day}<div className="text-muted-foreground">{row.timezone}</div></td>
              <td>{row.account}<div className="text-muted-foreground">{row.site}</div></td>
              <td>{row.campaign}<div className="text-muted-foreground">{row.level} · {row.object_id}</div></td>
              <td>{row.ad_type}<div>{row.window_days} 天</div></td>
              <td className="text-right">{row.currency} {row.spend}<div>{row.currency} {row.attributed_sales}</div></td>
              <td className="text-right">{row.clicks}<div>{row.orders}</div></td>
              <td>{row.as_of}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function History({ stores, initial }: { stores: string[]; initial?: string }) {
  const [store, setStore] = useState(initial || stores[0]);
  const history = useQuery({
    queryKey: ["ad-report-history", getStoredUser()?.username, store],
    queryFn: () => adReportsApi.history(store),
    gcTime: 0,
    retry: false,
  });
  return (
    <section className="space-y-4">
      <label className="flex items-center gap-2">
        店铺
        <select className="min-w-0 rounded-lg border border-border bg-surface p-2"
          value={store} onChange={(e) => setStore(e.target.value)}>
          {stores.map((name) => <option key={name}>{name}</option>)}
        </select>
      </label>
      {history.error ? (
        <div role="alert" className="text-danger">
          {history.error.message}
          <Button size="sm" variant="outline" onClick={() => history.refetch()}>重试</Button>
        </div>
      ) : history.data ? <ReportRows rows={history.data} history /> : <p role="status">正在加载历史记录…</p>}
    </section>
  );
}

function ReportContent({ stores }: { stores: string[] }) {
  const [tab, setTab] = useState<"import" | "history" | "review">("import");
  const showHistory = tab === "history";
  const [file, setFile] = useState<File>();
  const template = useMutation({ mutationFn: adReportsApi.download });
  const preview = useMutation({ mutationFn: adReportsApi.preview });
  const confirm = useMutation({ mutationFn: adReportsApi.confirm });
  const batch = confirm.data ?? preview.data;
  const busy = preview.isPending || confirm.isPending;
  const error = confirm.error ?? preview.error;
  const changed = batch?.rows.filter((row) => row.action === "new" || row.action === "revision").length ?? 0;
  const conflict = error instanceof ApiError && error.status === 409;

  return (
    <>
      <DialogHeader className="pr-7">
        <DialogTitle>广告报表</DialogTitle>
        <DialogDescription>仅支持模拟 CSV。确认后写入 AURA 的广告报表，不会更改平台投放。</DialogDescription>
      </DialogHeader>
      <div className="mb-4 flex gap-2 border-b border-border-subtle pb-3">
        <Button size="sm" variant={tab === "import" ? "secondary" : "ghost"} aria-pressed={tab === "import"}
          onClick={() => setTab("import")}>导入报表</Button>
        <Button size="sm" variant={showHistory ? "secondary" : "ghost"} aria-pressed={showHistory}
          disabled={busy} onClick={() => setTab("history")}>修订历史</Button>
        <Button size="sm" variant={tab === "review" ? "secondary" : "ghost"} aria-pressed={tab === "review"}
          disabled={busy} onClick={() => setTab("review")}>归因复盘</Button>
      </div>
      {showHistory && <History stores={stores} initial={batch?.store} />}
      {tab === "review" && <AdReview stores={stores} initial={batch?.store} />}
      <section hidden={tab !== "import"} className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" disabled={template.isPending} onClick={() => template.mutate()}>
            <Download className="size-4" />下载样例
          </Button>
          <span className="text-xs text-muted-foreground">请将样例中的「测试通勤店」替换为你有权限的店铺名称。</span>
        </div>
        {template.error && <p role="alert" className="text-danger">样例下载失败，请重试。</p>}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-surface-subtle p-3">
          <input type="file" accept=".csv,text/csv" aria-label="选择广告报表 CSV" disabled={busy}
            className="max-w-full text-xs file:mr-3 file:cursor-pointer file:rounded-md file:border file:border-border file:bg-surface file:px-3 file:py-2"
            onChange={(event) => {
              setFile(event.target.files?.[0]);
              preview.reset();
              confirm.reset();
            }} />
          <Button size="sm" disabled={!file || busy} variant={batch && !conflict ? "outline" : "default"}
            onClick={() => {
              confirm.reset();
              if (file) preview.mutate(file);
            }}>
            {preview.isPending ? "正在校验…" : batch ? "重新预览" : "预览报表"}
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-danger">
            {error instanceof ApiError ? error.message : "连接中断，请重新预览并核对修订历史。"}
          </p>
        )}
        {batch && (
          <>
            <div role="status">
              <h3 className="font-semibold">{confirm.data ? "导入结果" : "导入预览"} · {batch.store}</h3>
              <p className="mt-1 text-xs text-muted-foreground">
                共 {batch.rows.length} 行
                {Object.entries(actions).map(([action, label]) => (
                  <span key={action}> · {label} {batch.rows.filter((row) => row.action === action).length}</span>
                ))}
              </p>
            </div>
            <ReportRows rows={batch.rows} />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs text-muted-foreground">仅保存新增和修订行，历史版本可追溯。</span>
              {confirm.data ? (
                <Button onClick={() => setTab("history")}>查看修订历史</Button>
              ) : (
                <Button disabled={!changed || busy || !!error} onClick={() => confirm.mutate(batch.preview_id)}>
                  {confirm.isPending ? "正在导入…" : changed ? `确认导入 ${changed} 行` : "无可导入的变更"}
                </Button>
              )}
            </div>
          </>
        )}
      </section>
    </>
  );
}

export function AdReportsDialog({ stores }: { stores: string[] }) {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">广告报表</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] w-[94vw] max-w-6xl overflow-y-auto p-4 text-sm [overflow-wrap:anywhere] sm:p-6">
        <ReportContent stores={stores} />
      </DialogContent>
    </Dialog>
  );
}
