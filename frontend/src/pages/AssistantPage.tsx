import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUp,
  Download,
  MessageSquare,
  Paperclip,
  Plus,
  Printer,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { aiWorkspaceApi, type ChatMessage } from "@/api/aiWorkspace";
import { competitorsApi } from "@/api/competitors";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

const STARTER_PROMPTS = [
  "分析最近 7 天店铺销售额、毛利与保本 ROI 的核心异常点",
  "结合当前关注商品，总结竞品价格与卖点变动应对策略",
  "帮我起草一份针对高退款率 SKU 的运营复盘与整改清单",
  "记住：汇报财务数据时优先给出保本 ROI 与毛利率区间",
];

export function AssistantPage() {
  const qc = useQueryClient();
  const [activeId, setActiveId] = React.useState<string | null>(null);
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [sessionSearch, setSessionSearch] = React.useState("");
  const [input, setInput] = React.useState("");
  const [showContext, setShowContext] = React.useState(false);
  const [materials, setMaterials] = React.useState("");
  const [reportDate, setReportDate] = React.useState("__none__");
  const [watchId, setWatchId] = React.useState("__none__");
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const scrollEndRef = React.useRef<HTMLDivElement | null>(null);

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const sessionsQuery = useQuery({
    queryKey: ["chat-sessions", sessionSearch],
    queryFn: () =>
      sessionSearch.trim()
        ? aiWorkspaceApi.searchSessions(sessionSearch.trim())
        : aiWorkspaceApi.listSessions(),
  });

  const datesQuery = useQuery({
    queryKey: ["report-dates"],
    queryFn: operationsApi.getReportDates,
  });

  const watchesQuery = useQuery({
    queryKey: ["competitor-watches"],
    queryFn: competitorsApi.listWatches,
  });

  const historyQuery = useQuery({
    queryKey: ["chat-history", activeId],
    queryFn: () => aiWorkspaceApi.getHistory(activeId!),
    enabled: Boolean(activeId),
  });

  React.useEffect(() => {
    if (historyQuery.data) {
      setMessages(historyQuery.data);
    }
  }, [historyQuery.data]);

  React.useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const sendMutation = useMutation({
    mutationFn: (text: string) =>
      aiWorkspaceApi.sendChat({
        message: text,
        conversation_id: activeId,
        materials: materials.trim() || undefined,
        report_date: reportDate === "__none__" ? null : reportDate,
        watch_id: watchId === "__none__" ? null : Number(watchId),
      }),
    onMutate: (text) => {
      setErrorMsg(null);
      setMessages((prev) => [...prev, { role: "user", content: text }]);
      setInput("");
    },
    onSuccess: (res) => {
      if (res.conversation_id && res.conversation_id !== activeId) {
        setActiveId(res.conversation_id);
      }
      const reply = res.answer ?? res.reply ?? res.content ?? res.message ?? "";
      if (reply) {
        setMessages((prev) => [...prev, { role: "assistant", content: reply }]);
      }
      qc.invalidateQueries({ queryKey: ["chat-sessions"] });
      if (res.conversation_id) {
        qc.invalidateQueries({ queryKey: ["chat-history", res.conversation_id] });
      }
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "发送失败，请检查模型配置");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => aiWorkspaceApi.deleteSession(id),
    onSuccess: (_, id) => {
      if (activeId === id) {
        setActiveId(null);
        setMessages([]);
      }
      qc.invalidateQueries({ queryKey: ["chat-sessions"] });
    },
  });

  const handleSubmit = (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sendMutation.isPending) return;
    sendMutation.mutate(trimmed);
  };

  const sessions = sessionsQuery.data ?? [];

  return (
    <AppShell
      title="AI 助手"
      status={statusQuery.data}
      headerRight={
        <>
          <span className="hidden items-center gap-1.5 text-xs text-muted-foreground sm:inline-flex">
            <i
              className={cn(
                "h-1.5 w-1.5 rounded-full",
                statusQuery.data?.model ? "bg-success" : "bg-warning",
              )}
            />
            {statusQuery.data?.model ? "模型已就绪" : "未配置模型 Key"}
          </span>
          <Button
            variant="ghost"
            size="sm"
            disabled={!activeId}
            onClick={() => activeId && aiWorkspaceApi.exportSessionMarkdown(activeId)}
          >
            <Download className="h-3.5 w-3.5" />
            导出 .md
          </Button>
          <Button variant="ghost" size="sm" onClick={() => window.print()}>
            <Printer className="h-3.5 w-3.5" />
            打印
          </Button>
          <Button
            size="sm"
            onClick={() => {
              setActiveId(null);
              setMessages([]);
              setErrorMsg(null);
            }}
          >
            <Plus className="h-3.5 w-3.5" />
            新建会话
          </Button>
        </>
      }
    >
      <div className="grid h-[calc(100vh-116px)] grid-cols-1 gap-6 lg:grid-cols-[248px_minmax(0,1fr)]">
        {/* Left Session History Rail (Braintrust / Intercom style) */}
        <aside className="no-print hidden flex-col border-r border-border-subtle pr-4 lg:flex">
          <div className="relative mb-3">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
            <input
              type="search"
              value={sessionSearch}
              onChange={(e) => setSessionSearch(e.target.value)}
              placeholder="搜索会话…"
              className="h-8 w-full rounded-lg border border-border-subtle bg-surface-subtle/50 pl-8 pr-2.5 text-xs outline-none focus:border-border-strong focus:bg-surface"
            />
          </div>

          <div className="flex-1 space-y-0.5 overflow-y-auto">
            {sessions.length === 0 ? (
              <div className="px-2 py-8 text-center text-xs text-muted-foreground">
                暂无历史会话
              </div>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.conversation_id}
                  className={cn(
                    "group flex items-center justify-between gap-1 rounded-lg px-2.5 py-2 text-xs transition-colors cursor-pointer",
                    activeId === s.conversation_id
                      ? "bg-surface-subtle font-medium text-foreground"
                      : "text-muted-foreground hover:bg-surface-hover/60 hover:text-foreground",
                  )}
                  onClick={() => setActiveId(s.conversation_id)}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                    <span className="truncate">{s.title || "未命名会话"}</span>
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteMutation.mutate(s.conversation_id);
                    }}
                    className="opacity-0 group-hover:opacity-100 rounded p-0.5 text-muted-foreground hover:text-danger cursor-pointer"
                    title="删除会话"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Main Centered Conversation Stream (Braintrust / Slite style) */}
        <section className="flex min-h-0 flex-col">
          <div className="flex-1 overflow-y-auto px-1">
            {messages.length === 0 ? (
              <div className="mx-auto flex h-full max-w-[660px] flex-col justify-center py-8">
                <div className="mb-2 inline-flex h-9 w-9 items-center justify-center rounded-xl bg-surface-subtle text-foreground">
                  <Sparkles className="h-4 w-4" />
                </div>
                <h2 className="text-xl font-semibold tracking-tight text-foreground">
                  需要我协助分析哪项经营数据？
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  支持挂载日报日期、关注商品与业务资料；输入「记住：…」可保存长期运营偏好。
                </p>

                <div className="mt-6 grid gap-2 sm:grid-cols-2">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => sendMutation.mutate(prompt)}
                      className="rounded-lg border border-border-subtle bg-surface px-3.5 py-3 text-left text-xs leading-relaxed text-foreground-secondary transition-colors hover:border-border-strong hover:bg-surface-subtle/50 hover:text-foreground cursor-pointer"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="mx-auto max-w-[740px] space-y-6 py-4">
                {messages.map((m, idx) => (
                  <div
                    key={m.id ?? idx}
                    className={cn(
                      "flex flex-col",
                      m.role === "user" ? "items-end" : "items-start",
                    )}
                  >
                    {m.role === "user" ? (
                      <div className="max-w-[82%] rounded-2xl bg-surface-subtle px-4 py-2.5 text-[13.5px] leading-relaxed text-foreground whitespace-pre-wrap">
                        {m.content}
                      </div>
                    ) : (
                      <div className="w-full text-[13.5px] leading-7 text-foreground whitespace-pre-wrap">
                        {m.content}
                      </div>
                    )}
                  </div>
                ))}
                {sendMutation.isPending && (
                  <div className="text-xs text-muted-foreground animate-pulse">
                    正在调用运营 Agent 分析数据…
                  </div>
                )}
                <div ref={scrollEndRef} />
              </div>
            )}
          </div>

          {/* Slite-style Rich Bottom Composer */}
          <div className="no-print mx-auto w-full max-w-[740px] pt-3">
            {errorMsg && (
              <div className="mb-2 rounded-lg border border-danger-border bg-danger-soft px-3 py-1.5 text-xs text-danger">
                {errorMsg}
              </div>
            )}

            <form
              onSubmit={handleSubmit}
              className="rounded-xl border border-border bg-surface shadow-[0_2px_10px_rgba(0,0,0,0.03)] focus-within:border-border-strong"
            >
              <textarea
                rows={2}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSubmit();
                  }
                }}
                placeholder="输入运营问题，Enter 发送，Shift + Enter 换行…"
                className="w-full resize-none bg-transparent px-4 pt-3 pb-1 text-[13.5px] text-foreground outline-none placeholder:text-muted-foreground"
              />

              {showContext && (
                <div className="mx-3 mb-2 space-y-2 rounded-lg border border-border-subtle bg-surface-subtle/40 p-2.5">
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <Select value={reportDate} onValueChange={setReportDate}>
                      <SelectTrigger className="h-7 text-xs">
                        <SelectValue placeholder="挂载日报日期" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__none__">不指定日报日期</SelectItem>
                        {(datesQuery.data ?? []).map((d) => (
                          <SelectItem key={d} value={d}>
                            日报：{d}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <Select value={watchId} onValueChange={setWatchId}>
                      <SelectTrigger className="h-7 text-xs">
                        <SelectValue placeholder="挂载关注商品" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__none__">不指定关注商品</SelectItem>
                        {(watchesQuery.data ?? []).map((w) => (
                          <SelectItem key={w.id} value={String(w.id)}>
                            {w.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <textarea
                    rows={2}
                    value={materials}
                    onChange={(e) => setMaterials(e.target.value)}
                    placeholder="粘贴附加商品资料、活动方案或报表摘要…"
                    className="w-full rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs outline-none focus:border-foreground"
                  />
                </div>
              )}

              <div className="flex items-center justify-between px-3 pb-2.5 pt-1">
                <button
                  type="button"
                  onClick={() => setShowContext((v) => !v)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs transition-colors cursor-pointer",
                    showContext || reportDate !== "__none__" || watchId !== "__none__" || materials
                      ? "bg-surface-subtle font-medium text-foreground"
                      : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
                  )}
                >
                  <Paperclip className="h-3.5 w-3.5" />
                  附加上下文
                </button>
                <Button
                  type="submit"
                  size="icon"
                  disabled={!input.trim() || sendMutation.isPending}
                  className="h-7 w-7 rounded-lg"
                  aria-label="发送"
                >
                  <ArrowUp className="h-4 w-4" />
                </Button>
              </div>
            </form>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
