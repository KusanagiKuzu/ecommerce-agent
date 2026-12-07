import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  FileText,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
} from "lucide-react";
import { aiWorkspaceApi } from "@/api/aiWorkspace";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface ResearchWorkbenchPageProps {
  kind: "market" | "consumer";
}

export function ResearchWorkbenchPage({ kind }: ResearchWorkbenchPageProps) {
  const qc = useQueryClient();
  const title = kind === "market" ? "市场趋势与推广" : "商品开发洞察";
  const [selectedId, setSelectedId] = React.useState<number | null>(null);
  const [newTopic, setNewTopic] = React.useState("");
  const [notice, setNotice] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const listQuery = useQuery({
    queryKey: ["research-list", kind],
    queryFn: () => aiWorkspaceApi.listResearch(kind),
  });

  React.useEffect(() => {
    const items = listQuery.data;
    if (items?.length && !items.some((i) => i.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [listQuery.data, selectedId]);

  const detailQuery = useQuery({
    queryKey: ["research-detail", selectedId],
    queryFn: () => aiWorkspaceApi.getResearch(selectedId!),
    enabled: selectedId != null,
  });

  const createMutation = useMutation({
    mutationFn: () => aiWorkspaceApi.createResearch({ topic: newTopic.trim(), kind }),
    onSuccess: (created) => {
      setNewTopic("");
      setSelectedId(created.id);
      setNotice({ type: "ok", text: `已创建研究主题：${created.topic}` });
      qc.invalidateQueries({ queryKey: ["research-list", kind] });
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "创建失败" }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => aiWorkspaceApi.deleteResearch(id),
    onSuccess: (_, id) => {
      if (selectedId === id) setSelectedId(null);
      qc.invalidateQueries({ queryKey: ["research-list", kind] });
    },
  });

  const reportMutation = useMutation({
    mutationFn: (id: number) => aiWorkspaceApi.generateResearchReport(id),
    onSuccess: () => {
      setNotice({ type: "ok", text: "研究分析报告已生成" });
      qc.invalidateQueries({ queryKey: ["research-detail", selectedId] });
      qc.invalidateQueries({ queryKey: ["research-list", kind] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "报告生成失败",
      }),
  });

  const approveMutation = useMutation({
    mutationFn: ({ researchId, evidenceId }: { researchId: number; evidenceId: number }) =>
      aiWorkspaceApi.approveResearchSource(researchId, evidenceId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["research-detail", selectedId] }),
  });

  const refreshMutation = useMutation({
    mutationFn: ({ researchId, evidenceId }: { researchId: number; evidenceId: number }) =>
      aiWorkspaceApi.refreshResearchSource(researchId, evidenceId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["research-detail", selectedId] }),
  });

  const items = listQuery.data ?? [];
  const detail = detailQuery.data;

  return (
    <AppShell
      title={title}
      status={statusQuery.data}
      headerRight={
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (newTopic.trim()) createMutation.mutate();
          }}
          className="flex items-center gap-2"
        >
          <input
            value={newTopic}
            onChange={(e) => setNewTopic(e.target.value)}
            placeholder={
              kind === "market"
                ? "输入市场研究主题，如「桌面便携风扇」…"
                : "输入商品开发主题，如「通勤防盗双肩包」…"
            }
            className="h-8 w-56 rounded-lg border border-border-subtle bg-surface-subtle/60 px-3 text-xs outline-none focus:border-border-strong focus:bg-surface sm:w-64"
          />
          <Button type="submit" disabled={!newTopic.trim() || createMutation.isPending}>
            <Plus className="h-3.5 w-3.5" />
            新建研究
          </Button>
        </form>
      }
    >
      {notice && (
        <div
          className={cn(
            "mb-5 flex items-center justify-between rounded-lg border px-3.5 py-2 text-xs",
            notice.type === "ok"
              ? "border-success-border bg-success-soft text-success"
              : "border-danger-border bg-danger-soft text-danger",
          )}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            关闭
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[260px_minmax(0,1fr)]">
        {/* Left Project List */}
        <aside className="border-b border-border-subtle pb-5 lg:border-r lg:border-b-0 lg:pr-5 lg:pb-0">
          <div className="mb-2.5 text-xs font-medium text-muted-foreground">
            研究项目（{items.length}）
          </div>
          <div className="space-y-0.5">
            {items.length === 0 ? (
              <div className="py-8 text-xs text-muted-foreground">
                暂无研究项目，请在右上角输入主题新建。
              </div>
            ) : (
              items.map((item) => (
                <div
                  key={item.id}
                  onClick={() => setSelectedId(item.id)}
                  className={cn(
                    "group flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors cursor-pointer",
                    selectedId === item.id
                      ? "bg-surface-subtle font-medium text-foreground"
                      : "text-muted-foreground hover:bg-surface-hover/60 hover:text-foreground",
                  )}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <i
                      className={cn(
                        "h-1.5 w-1.5 shrink-0 rounded-full",
                        item.has_report ? "bg-success" : "bg-border-strong",
                      )}
                    />
                    <span className="truncate">{item.topic}</span>
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteMutation.mutate(item.id);
                    }}
                    className="opacity-0 group-hover:opacity-100 rounded p-0.5 text-muted-foreground hover:text-danger cursor-pointer"
                    title="删除研究"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Right Detail Workspace */}
        <section className="min-w-0 space-y-6">
          {!detail ? (
            <div className="py-16 text-center text-xs text-muted-foreground">
              {detailQuery.isLoading
                ? "正在加载研究详情…"
                : "选择左侧研究项目，或在右上角新建一个主题。"}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle pb-4">
                <div>
                  <h2 className="text-lg font-semibold tracking-tight text-foreground">
                    {detail.topic}
                  </h2>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    已采集证据任务 {detail.tasks.length} 项
                    {detail.report?.updated_at
                      ? ` · 报告更新于 ${new Date(detail.report.updated_at).toLocaleString("zh-CN")}`
                      : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    asChild
                  >
                    <a href={`/legacy#${kind}`}>MCP 高级取数</a>
                  </Button>
                  <Button
                    size="sm"
                    disabled={reportMutation.isPending}
                    onClick={() => reportMutation.mutate(detail.id)}
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {reportMutation.isPending ? "生成报告中…" : "生成分析报告"}
                  </Button>
                </div>
              </div>

              {/* Tasks / Evidence Table */}
              <div>
                <h3 className="mb-2.5 text-xs font-semibold text-foreground">
                  数据源采集任务
                </h3>
                {detail.tasks.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-border py-8 text-center text-xs text-muted-foreground">
                    暂未挂载数据源任务。可直接点击右上角「生成分析报告」，或通过「MCP 高级取数」拉取平台商品与评论证据。
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full border-collapse text-xs">
                      <thead>
                        <tr className="border-b border-border text-muted-foreground">
                          <th className="py-2 pr-4 text-left font-medium">ID</th>
                          <th className="py-2 px-4 text-left font-medium">平台</th>
                          <th className="py-2 px-4 text-left font-medium">类型</th>
                          <th className="py-2 px-4 text-left font-medium">状态</th>
                          <th className="py-2 pl-4 text-right font-medium">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border-subtle">
                        {detail.tasks.map((t) => (
                          <tr key={t.id} className="hover:bg-surface-hover/50">
                            <td className="py-2.5 pr-4 font-mono text-muted-foreground">
                              #{t.id}
                            </td>
                            <td className="py-2.5 px-4 text-foreground">{t.platform}</td>
                            <td className="py-2.5 px-4 text-foreground-secondary">
                              {t.kind}
                            </td>
                            <td className="py-2.5 px-4 text-foreground-secondary">
                              {t.state || (t.has_result ? "已完成" : "待执行")}
                            </td>
                            <td className="py-2.5 pl-4 text-right whitespace-nowrap">
                              <div className="inline-flex gap-1">
                                {t.can_approve && (
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() =>
                                      approveMutation.mutate({
                                        researchId: detail.id,
                                        evidenceId: t.id,
                                      })
                                    }
                                  >
                                    <Check className="h-3 w-3" />
                                    确认取数
                                  </Button>
                                )}
                                {t.has_task && (
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() =>
                                      refreshMutation.mutate({
                                        researchId: detail.id,
                                        evidenceId: t.id,
                                      })
                                    }
                                  >
                                    <RefreshCw className="h-3 w-3" />
                                    刷新
                                  </Button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Saved Report */}
              {detail.report?.report && (
                <div className="border-t border-border-subtle pt-5">
                  <div className="mb-3 flex items-center gap-2 text-xs font-semibold text-foreground">
                    <FileText className="h-3.5 w-3.5" />
                    研究分析报告
                  </div>
                  <div className="whitespace-pre-wrap text-[13.5px] leading-7 text-foreground-secondary">
                    {detail.report.report}
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </AppShell>
  );
}
