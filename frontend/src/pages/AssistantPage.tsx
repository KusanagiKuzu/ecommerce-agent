import { useTrialTasks } from "@/components/operations/TrialTasks";
import { Link, useLocation, useNavigate } from "react-router-dom";
import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUp,
  Check,
  Copy,
  Download,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Pencil,
  Plus,
  Printer,
  RotateCcw,
  Search,
  Sparkles,
  Square,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { aiWorkspaceApi, parseTrace, type ChatMessage } from "@/api/aiWorkspace";
import { ExecutionTrace } from "@/components/chat/ExecutionTrace";
import { competitorsApi } from "@/api/competitors";
import { operationsApi } from "@/api/operations";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import { PermissionsButton } from "@/components/chat/ToolPermissions";
import { useSkills } from "@/components/skills/useSkills";
import { skillsApi } from "@/api/skills";
import { SkillCenter } from "@/components/skills/SkillCenter";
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
  "帮我起草一份针对高退款率商品的运营复盘与整改清单",
  "记住：汇报财务数据时优先给出保本 ROI 与毛利率区间",
];

const RAIL_WIDTH_KEY = "assistant_rail_width";
const DEMO_PROMPTS = [
  "哪些任务需要我介入？",
  "启动广告调查 #1，观察1天，核对费用变化时订单是否保持",
  "查看我的经营任务",
  "查看未读经营汇报",
];

export function AssistantPage() {
  const qc = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  const { investigation, draft } = location.state ?? {};
  const [activeId, setActiveId] = React.useState<string | null>(
    typeof investigation === "string" ? investigation : null,
  );
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [sessionSearch, setSessionSearch] = React.useState("");
  const [input, setInput] = React.useState(activeId && typeof draft === "string" ? draft : "");
  React.useEffect(() => {
    if (draft) navigate(location.pathname, { replace: true, state: { investigation } });
  }, [draft, investigation, location.pathname, navigate]);
  const skills = useSkills(input, setInput, activeId);
  const [showContext, setShowContext] = React.useState(false);
  const [materials, setMaterials] = React.useState("");
  const [reportDate, setReportDate] = React.useState("__none__");
  const [watchId, setWatchId] = React.useState("__none__");
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  // Streaming state
  const [streaming, setStreaming] = React.useState(false);
  const [streamStatus, setStreamStatus] = React.useState<string | null>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const activeConvRef = React.useRef<string | null>(null);

  // Resizable & collapsible session rail (Claude style)
  const [railOpen, setRailOpen] = React.useState(() => window.matchMedia("(min-width: 1024px)").matches);
  React.useEffect(() => {
    const media = window.matchMedia("(min-width: 1024px)");
    const resize = () => setRailOpen(media.matches);
    media.addEventListener("change", resize);
    return () => media.removeEventListener("change", resize);
  }, []);
  function closeMobileHistory() {
    if (!window.matchMedia("(min-width: 1024px)").matches) setRailOpen(false);
  }
  const [railWidth, setRailWidth] = React.useState(() => {
    try {
      const saved = Number(localStorage.getItem(RAIL_WIDTH_KEY));
      if (saved >= 200 && saved <= 420) return saved;
    } catch {
      // ignore
    }
    return 256;
  });
  const draggingRef = React.useRef(false);
  const railRef = React.useRef<HTMLElement | null>(null);
  const railWidthRef = React.useRef(railWidth);
  railWidthRef.current = railWidth;

  // Inline editing & rename state
  const [editingMsgIdx, setEditingMsgIdx] = React.useState<number | null>(null);
  const [editingText, setEditingText] = React.useState("");
  const [renamingId, setRenamingId] = React.useState<string | null>(null);
  const [renameText, setRenameText] = React.useState("");
  const [copiedIdx, setCopiedIdx] = React.useState<number | null>(null);

  const scrollEndRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    activeConvRef.current = activeId;
  }, [activeId]);

  React.useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current || !railRef.current) return;
      const left = railRef.current.getBoundingClientRect().left;
      const next = Math.min(440, Math.max(200, Math.round(e.clientX - left)));
      railWidthRef.current = next;
      setRailWidth(next);
    };
    const onUp = () => {
      if (!draggingRef.current) return;
      draggingRef.current = false;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      try {
        localStorage.setItem(RAIL_WIDTH_KEY, String(railWidthRef.current));
      } catch {
        // ignore
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (draggingRef.current) {
        draggingRef.current = false;
        document.body.style.cursor = "";
        document.body.style.userSelect = "";
      }
    };
  }, []);

  React.useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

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

  const trials = useTrialTasks();
  const investigations = trials.isError ? [] : trials.data ?? [];
  const report = investigations[0]?.report;
  const initialVisit = React.useRef(!activeId);
  React.useEffect(() => {
    if (!initialVisit.current) return;
    if (activeId || input || streaming || sessionSearch) initialVisit.current = false;
    else if (report && trials.isFetchedAfterMount) {
      initialVisit.current = false;
      setActiveId(report);
    }
  }, [activeId, input, streaming, sessionSearch, report, trials.isFetchedAfterMount]);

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
    enabled: Boolean(activeId) && !streaming,
  });

  React.useEffect(() => {
    if (historyQuery.data && !streaming && !historyQuery.isFetching) {
      setMessages(historyQuery.data);
    }
  }, [historyQuery.data, historyQuery.isFetching, streaming]);

  React.useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, streaming]);

  const sendMessage = async (text: string, overrideConvId?: string | null, previous?: ChatMessage) => {
    const trimmed = text.trim();
    if (!trimmed || streaming) return;
    const create = /^(?:\/创建技能|(?:帮我)?创建(?:一个)?(?:专门)?(.*?)(?:技能|skill))[\s：:]*(.*)$/is.exec(trimmed);
    if (!previous && create) {
      skills.setCenter({ create: true, brief: [create[1], create[2]].filter(Boolean).join(" ") });
      setInput("");
      return;
    }
    const skillId = previous ? previous.skill?.id : skills.selected?.id;

    const targetConvId = overrideConvId !== undefined ? overrideConvId : activeId;
    // 上轮的历史响应可能在本轮落库之后才返回，不能让它覆盖新回复。
    if (targetConvId) {
      void qc.cancelQueries({ queryKey: ["chat-history", targetConvId], exact: true });
    }
    setErrorMsg(null);
    setStreaming(true);
    setStreamStatus("正在提交请求…");
    setInput("");

    // Append user bubble + empty assistant placeholder for live token streaming
    setMessages((prev) => [
      ...prev,
      { role: "user", content: trimmed },
      { role: "assistant", content: "" },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    activeConvRef.current = targetConvId;

    let resolvedConvId = targetConvId;
    let receivedTokens = false;
    let accepted = false;

    try {
      await aiWorkspaceApi.streamChat(
        {
          message: trimmed,
          skill_id: skillId,
          skill_mode: skillId ? "manual" : previous ? "off" : skills.mode,
          conversation_id: targetConvId,
          materials: materials.trim() || undefined,
          report_date: reportDate === "__none__" ? null : reportDate,
          watch_id: watchId === "__none__" ? null : Number(watchId),
        },
        {
          onMeta: (convId) => {
            if (controller.signal.aborted || accepted) return;
            accepted = true;
            if (!previous) skills.sent();
            resolvedConvId = convId;
            activeConvRef.current = convId;
            setActiveId(convId);
          },
          onSkill: (skill) => {
            setMessages(prev => prev.map((m, i) => i === prev.length - 2 ? { ...m, skill } : m));
          },
          onStatus: (statusText) => {
            if (statusText) setStreamStatus(statusText);
          },
          onTrace: (event) => {
            setStreamStatus(null);
            setMessages(prev => prev.map((m, i) => i === prev.length - 1 && m.role === "assistant"
              ? { ...m, trace: [...(m.trace ?? []), event] } : m));
          },
          onToken: (delta) => {
            receivedTokens = true;
            setStreamStatus(null);
            setMessages((prev) => {
              const next = [...prev];
              const last = next[next.length - 1];
              if (last && last.role === "assistant") {
                next[next.length - 1] = { ...last, content: last.content + delta };
              }
              return next;
            });
          },
          onResult: (data) => {
            const finalAnswer = String(data.answer ?? data.reply ?? "");
            const trace = parseTrace(data.trace);
            if ((finalAnswer && !receivedTokens) || trace?.length) {
              setMessages((prev) => {
                const next = [...prev];
                const last = next[next.length - 1];
                if (last && last.role === "assistant") {
                  next[next.length - 1] = { ...last, content: finalAnswer || last.content,
                    trace: trace?.length ? trace : last.trace };
                }
                return next;
              });
            }
          },
          onStopped: () => {
            setStreamStatus("已停止生成");
          },
          onError: (msg) => {
            setErrorMsg(msg);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as { name?: string })?.name !== "AbortError") {
        if (!accepted) {
          setInput(current => current || trimmed);
          setMessages(prev => prev.slice(0, -2));
        }
        setErrorMsg(err instanceof Error ? err.message : "发送失败，请检查模型配置");
      }
    } finally {
      if (abortRef.current === controller) {
        setStreaming(false);
        setStreamStatus(null);
        abortRef.current = null;
      }
      qc.invalidateQueries({ queryKey: ["chat-sessions"] });
      if (resolvedConvId) {
        qc.invalidateQueries({ queryKey: ["chat-history", resolvedConvId] });
      }
    }
  };

  const handleStop = async () => {
    const convId = activeConvRef.current;
    const stopping = abortRef.current;
    abortRef.current?.abort();
    if (convId) {
      try {
        await aiWorkspaceApi.stopSession(convId);
      } catch {
        // ignore
      }
    }
    if (abortRef.current === stopping) {
      setStreaming(false);
      setStreamStatus(null);
    }
    if (convId) {
      qc.invalidateQueries({ queryKey: ["chat-history", convId] });
    }
  };

  // Validate the old role before truncating any saved messages.
  const canReplay = async (msg: ChatMessage) => {
    if (!msg.skill) return true;
    try {
      const current = await skillsApi.detail(msg.skill.id);
      if (current.enabled && current.revision === msg.skill.revision) return true;
    } catch {
      // Deleted, inaccessible, or offline. Preserve the original conversation.
    }
    setErrorMsg("原技能已变化或不可用，已保留历史。请重新选择技能并发送新消息。");
    return false;
  };

  const handleEditAndResend = async (msg: ChatMessage, idx: number) => {
    const newText = editingText.trim();
    if (!newText || streaming || !(await canReplay(msg))) return;
    setEditingMsgIdx(null);
    if (activeId && msg.id) {
      try {
        await aiWorkspaceApi.truncateSession(activeId, msg.id, true);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "截断历史失败");
        return;
      }
    }
    setMessages((prev) => prev.slice(0, idx));
    await sendMessage(newText, activeId, msg);
  };

  const handleWithdraw = async (msg: ChatMessage, idx: number) => {
    if (streaming) return;
    if (msg.id) {
      try {
        await aiWorkspaceApi.withdrawMessage(msg.id);
        if (activeId) {
          qc.invalidateQueries({ queryKey: ["chat-history", activeId] });
          qc.invalidateQueries({ queryKey: ["chat-sessions"] });
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "撤回失败");
      }
    } else {
      setMessages((prev) => prev.slice(0, idx));
    }
  };

  const handleRegenerate = async (assistantIdx: number) => {
    if (streaming) return;
    const prevUser = messages[assistantIdx - 1];
    if (!prevUser || prevUser.role !== "user" || !(await canReplay(prevUser))) return;
    if (activeId && prevUser.id) {
      try {
        await aiWorkspaceApi.truncateSession(activeId, prevUser.id, true);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "重新生成失败");
        return;
      }
    }
    setMessages((prev) => prev.slice(0, assistantIdx - 1));
    await sendMessage(prevUser.content, activeId, prevUser);
  };

  const deleteMutation = useMutation({
    mutationFn: (id: string) => aiWorkspaceApi.deleteSession(id),
    onMutate: async (id) => {
      setErrorMsg(null);
      await qc.cancelQueries({ queryKey: ["chat-sessions"] });
      const prev = qc.getQueryData<typeof sessions>(["chat-sessions", sessionSearch]);
      if (prev) {
        qc.setQueryData(
          ["chat-sessions", sessionSearch],
          prev.filter((s) => s.conversation_id !== id),
        );
      }
      if (activeId === id) {
        skills.reset();
        setActiveId(null);
        setMessages([]);
      }
      return { prev };
    },
    onError: (err, _id, ctx) => {
      if (ctx?.prev) {
        qc.setQueryData(["chat-sessions", sessionSearch], ctx.prev);
      }
      setErrorMsg(err instanceof Error ? err.message : "删除会话失败");
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["chat-sessions"] });
    },
  });

  const renameMutation = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      aiWorkspaceApi.renameSession(id, title),
    onSuccess: () => {
      setRenamingId(null);
      qc.invalidateQueries({ queryKey: ["chat-sessions"] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "重命名会话失败");
    },
  });

  const copyText = async (text: string, idx: number) => {
    await navigator.clipboard.writeText(text);
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx(null), 1500);
  };

  const sessions = sessionsQuery.data ?? [];

  return (
    <AppShell
      title="AI 助手"
      fullBleed
      status={statusQuery.data}
      headerRight={
        <>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setRailOpen((v) => !v)}
            aria-expanded={railOpen}
            title={railOpen ? "收起会话历史栏" : "展开会话历史栏"}
          >
            {railOpen ? (
              <PanelLeftClose className="h-4 w-4" />
            ) : (
              <PanelLeftOpen className="h-4 w-4" />
            )}
            <span className="hidden sm:inline">{railOpen ? "收起历史" : "会话历史"}</span>
          </Button>
          <span className="hidden items-center gap-1.5 text-xs text-muted-foreground md:inline-flex">
            <i
              className={cn(
                "h-1.5 w-1.5 rounded-full",
                statusQuery.data?.model ? "bg-success" : "bg-warning",
              )}
            />
            {statusQuery.data?.jd_limited_ai ? "限次调查分类" : statusQuery.data?.model ? "模型已就绪" : "未配置模型 Key"}
          </span>
          <Button
            variant="ghost"
            size="sm"
            title="导出 .md"
            disabled={!activeId}
            onClick={() => activeId && aiWorkspaceApi.exportSessionMarkdown(activeId)}
          >
            <Download className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">导出 .md</span>
          </Button>
          <Button variant="ghost" size="sm" title="打印" onClick={() => window.print()}>
            <Printer className="h-3.5 w-3.5" />
            <span className="hidden md:inline">打印</span>
          </Button>
          {!railOpen && (
            <Button
              size="sm"
              title="新建会话"
              onClick={() => {
                if (streaming) handleStop();
                skills.switchSession(null);
                setActiveId(null);
                setMessages([]);
                setErrorMsg(null);
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">新建会话</span>
            </Button>
          )}
        </>
      }
    >
      <div className="flex h-[calc(100dvh-64px)] min-h-0 w-full">
        {/* Flush edge-to-edge Claude-style Collapsible + Draggable Resizable Session Panel */}
        {railOpen && (
          <>
            <aside
              ref={railRef}
              style={{ width: `${railWidth}px` }}
              className="no-print flex shrink-0 flex-col bg-sidebar/55 px-3 py-3 max-lg:!w-full"
            >
              <Button
                size="default"
                className="mb-2.5 w-full justify-start gap-2"
                onClick={() => {
                  closeMobileHistory();
                  if (streaming) handleStop();
                  skills.switchSession(null);
                  setActiveId(null);
                  setMessages([]);
                  setErrorMsg(null);
                }}
              >
                <Plus className="h-4 w-4" />
                新建会话
              </Button>

              <div className="relative mb-3">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  type="search"
                  value={sessionSearch}
                  onChange={(e) => setSessionSearch(e.target.value)}
                  placeholder="搜索历史会话…"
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
                      onClick={() => {
                        if (renamingId === s.conversation_id) return;
                        if (streaming) handleStop();
                        setEditingMsgIdx(null);
                        setErrorMsg(null);
                        skills.switchSession(s.conversation_id);
                        setActiveId(s.conversation_id);
                        closeMobileHistory();
                      }}
                    >
                      {renamingId === s.conversation_id ? (
                        <form
                          className="flex flex-1 items-center gap-1"
                          onSubmit={(e) => {
                            e.preventDefault();
                            if (renameText.trim()) {
                              renameMutation.mutate({
                                id: s.conversation_id,
                                title: renameText.trim(),
                              });
                            }
                          }}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            autoFocus
                            value={renameText}
                            onChange={(e) => setRenameText(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Escape") setRenamingId(null);
                            }}
                            className="h-6 flex-1 rounded border border-border-strong bg-surface px-1.5 text-xs text-foreground outline-none"
                          />
                          <button
                            type="submit"
                            className="p-0.5 text-success cursor-pointer"
                            title="保存"
                          >
                            <Check className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setRenamingId(null)}
                            className="p-0.5 text-muted-foreground cursor-pointer"
                            title="取消"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </form>
                      ) : (
                        <>
                          <span className="flex items-center gap-2 min-w-0">
                            <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                            <span className="truncate">{s.title || "未命名会话"}</span>
                          </span>
                          <span className="flex shrink-0 items-center gap-0.5 opacity-0 group-hover:opacity-100">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setRenamingId(s.conversation_id);
                                setRenameText(s.title || "");
                              }}
                              className="rounded p-0.5 text-muted-foreground hover:text-foreground cursor-pointer"
                              title="重命名"
                            >
                              <Pencil className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                deleteMutation.mutate(s.conversation_id);
                              }}
                              className="rounded p-0.5 text-muted-foreground hover:text-danger cursor-pointer"
                              title="删除会话"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </span>
                        </>
                      )}
                    </div>
                  ))
                )}
              </div>
            </aside>

            {/* Full-height Draggable Resize Handle */}
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="拖动调整会话栏宽度"
              onMouseDown={() => {
                draggingRef.current = true;
                document.body.style.cursor = "col-resize";
                document.body.style.userSelect = "none";
              }}
              className="no-print hidden w-1.5 shrink-0 cursor-col-resize items-center justify-center group lg:flex"
              title="左右拖动调整宽度"
            >
              <div className="h-full w-px bg-border-subtle transition-colors group-hover:w-[2px] group-hover:bg-foreground/30" />
            </div>
          </>
        )}

        {/* Main Centered Conversation Canvas (Claude full-bleed style) */}
        <section className={cn("flex min-w-0 flex-1 flex-col bg-canvas", railOpen && "max-lg:hidden")}>
          {activeId && investigations.some(t => t.report === activeId || t.conversation === activeId) && (
            <div className="flex items-center justify-between gap-2 border-b border-border-subtle bg-surface-subtle px-4 py-2 text-xs">
              <span>京东模拟店 · 真实报价未核实</span>
              <Link className="shrink-0 font-medium underline underline-offset-4" to="/tasks">查看方案、审批与复盘</Link>
            </div>
          )}
          {statusQuery.data?.jd_limited_ai && (
            <div role="note" className="border-b border-border-subtle px-4 py-2 text-xs">
              部分追问会发送至 DeepSeek 判断调查方向，按用量计费。请勿输入个人信息或真实店铺资料。
            </div>
          )}
          {statusQuery.data?.live_demo && (
            <div className="border-b border-border-subtle bg-surface-subtle px-4 py-2 text-center text-xs text-foreground-secondary">
              <strong className="font-medium text-foreground">人工测试 · 模拟经营数据</strong>
              <span className="ml-2">真实调用 DeepSeek，按实际用量计费</span>
            </div>
          )}
          <div className="flex-1 overflow-y-auto px-6 py-4">
            {messages.length === 0 ? (
              <div className="mx-auto flex min-h-full max-w-[820px] flex-col justify-center py-8">
                <div className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-xl bg-surface-subtle text-foreground">
                  <Sparkles className="h-4 w-4" />
                </div>
                <h2 className="text-[22px] font-semibold tracking-tight text-foreground">
                  需要我协助分析哪项经营数据？
                </h2>

                {report && !activeId && (
                  <Button className="mt-4 self-start" onClick={() => setActiveId(report)}>查看京东模拟店经营汇报</Button>
                )}
                <div className="mt-6 grid gap-2.5 sm:grid-cols-2">
                  {(statusQuery.data?.live_demo ? DEMO_PROMPTS : STARTER_PROMPTS).map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => sendMessage(prompt)}
                      className="rounded-xl border border-border-subtle bg-surface px-4 py-3 text-left text-xs leading-relaxed text-foreground-secondary transition-colors hover:border-border-strong hover:bg-surface-subtle/50 hover:text-foreground cursor-pointer"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="mx-auto max-w-[920px] space-y-6 py-4">
                {messages.map((m, idx) => (
                  <div
                    key={m.id == null ? `sending-${idx}` : m.id}
                    className={cn(
                      "group flex flex-col",
                      m.role === "user" ? "items-end" : "items-start",
                    )}
                  >
                    {m.skill && <div className="mb-1.5 text-xs text-muted-foreground" title={m.skill.role}>
                      {m.skill.selection === "auto" ? "自动匹配" : "指定技能"} · {m.skill.display_name}
                    </div>}
                    {m.role === "user" ? (
                      editingMsgIdx === idx ? (
                        <div className="w-full max-w-[85%] rounded-xl border border-border-strong bg-surface p-3 space-y-2.5">
                          <textarea
                            rows={3}
                            autoFocus
                            value={editingText}
                            onChange={(e) => setEditingText(e.target.value)}
                            className="w-full resize-none bg-transparent text-sm text-foreground outline-none"
                          />
                          <div className="flex justify-end gap-2">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setEditingMsgIdx(null)}
                            >
                              取消
                            </Button>
                            <Button
                              size="sm"
                              onClick={() => handleEditAndResend(m, idx)}
                            >
                              保存并重发
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="max-w-[82%] rounded-2xl bg-surface-subtle px-4 py-2.5 text-base leading-relaxed text-foreground whitespace-pre-wrap">
                            {m.content}
                          </div>
                          <div className="no-print mt-1 flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                            <button
                              type="button"
                              disabled={streaming}
                              onClick={() => {
                                setEditingMsgIdx(idx);
                                setEditingText(m.content);
                              }}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                            >
                              <Pencil className="h-3 w-3" />
                              编辑
                            </button>
                            <button
                              type="button"
                              disabled={streaming}
                              onClick={() => handleWithdraw(m, idx)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-danger-soft hover:text-danger cursor-pointer"
                            >
                              <Undo2 className="h-3 w-3" />
                              撤回
                            </button>
                            <button
                              type="button"
                              onClick={() => copyText(m.content, idx)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                            >
                              {copiedIdx === idx ? (
                                <Check className="h-3 w-3 text-success" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                              {copiedIdx === idx ? "已复制" : "复制"}
                            </button>
                          </div>
                        </>
                      )
                    ) : (
                      <div className="w-full">
                        {!!m.trace?.length && <ExecutionTrace events={m.trace}
                          latest={idx === messages.length - 1} live={streaming && idx === messages.length - 1} />}
                        {m.content ? (
                          <MarkdownContent content={m.content} blockRemoteImages={!!messages[idx - 1]?.skill} />
                        ) : (
                          streaming && !m.trace?.length &&
                          idx === messages.length - 1 && (
                            <div className="inline-flex items-center gap-2 text-xs text-muted-foreground">
                              <span className="h-2 w-2 rounded-full bg-foreground/60 animate-ping" />
                              {streamStatus || "正在生成回复…"}
                            </div>
                          )
                        )}
                        {m.content && (!streaming || idx < messages.length - 1) && (
                          <div className="no-print mt-2 flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                            <button
                              type="button"
                              onClick={() => copyText(m.content, idx)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                            >
                              {copiedIdx === idx ? (
                                <Check className="h-3 w-3 text-success" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                              {copiedIdx === idx ? "已复制" : "复制"}
                            </button>
                            <button
                              type="button"
                              disabled={streaming}
                              onClick={() => handleRegenerate(idx)}
                              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                            >
                              <RotateCcw className="h-3 w-3" />
                              重新生成
                            </button>
                            <button type="button" className="rounded px-2 py-1 text-xs text-muted-foreground hover:bg-surface-hover"
                              onClick={() => skills.setCenter({ create: true, brief: messages.slice(Math.max(0, idx - 5), idx + 1)
                                .filter(item => item.role === "user" || item.role === "assistant")
                                .map(item => (item.role === "user" ? "用户" : "助手") + "：" + item.content).join("\n").slice(-12000) })}>
                              保存为技能
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}
                <div ref={scrollEndRef} />
              </div>
            )}
          </div>

          {/* Claude-style Rich Bottom Composer with Streaming Stop Button */}
          <div className="no-print mx-auto w-full max-w-[940px] px-6 pb-5 pt-2">
            {errorMsg && (
              <div className="mb-2 flex items-center justify-between rounded-lg border border-danger-border bg-danger-soft px-3 py-1.5 text-xs text-danger">
                <span>{errorMsg}</span>
                <button
                  type="button"
                  onClick={() => setErrorMsg(null)}
                  className="opacity-70 hover:opacity-100 cursor-pointer"
                >
                  关闭
                </button>
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!skills.consume()) sendMessage(input);
              }}
              className="relative rounded-2xl border border-border bg-surface shadow-[0_2px_12px_rgba(0,0,0,0.04)] focus-within:border-border-strong"
            >
              {skills.panel}
              <textarea
                ref={skills.textarea}
                aria-controls={skills.open ? "skill-menu" : undefined}
                aria-label="向 AI 助手提问"
                rows={2}
                value={input}
                onChange={(e) => skills.onInput(e.target.value)}
                onKeyDown={(e) => {
                  if (skills.onKey(e)) return;
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    sendMessage(input);
                  }
                }}
                placeholder="向电商运营 Agent 提问，Enter 发送，Shift + Enter 换行…"
                className="w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-base text-foreground outline-none placeholder:text-muted-foreground"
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

              <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowContext((v) => !v)}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs transition-colors cursor-pointer",
                      showContext || reportDate !== "__none__" || watchId !== "__none__" || materials
                        ? "bg-surface-subtle font-medium text-foreground"
                        : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
                    )}
                  >
                    <Paperclip className="h-3.5 w-3.5" />
                    附加上下文
                  </button>
                  {skills.controls}
                  <PermissionsButton />
                  {streaming && streamStatus && (
                    <span className="text-xs text-muted-foreground">
                      {streamStatus}
                    </span>
                  )}
                </div>

                {streaming ? (
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    onClick={handleStop}
                    className="h-7 rounded-lg px-2.5 text-xs"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    停止生成
                  </Button>
                ) : (
                  <Button
                    type="submit"
                    size="icon"
                    disabled={!input.trim()}
                    className="h-7 w-7 rounded-lg"
                    aria-label="发送"
                  >
                    <ArrowUp className="h-4 w-4" />
                  </Button>
                )}
              </div>
            </form>
          </div>
        </section>
      </div>
      {skills.center && <SkillCenter items={skills.data} initial={skills.center}
        onChoose={skills.choose} onClose={() => skills.setCenter(undefined)}
        onUnavailable={id => { if (skills.selected?.id === id) skills.reset(); }} />}
    </AppShell>
  );
}
