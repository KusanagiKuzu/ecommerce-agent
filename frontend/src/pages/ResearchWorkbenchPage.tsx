import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Database,
  Download,
  ExternalLink,
  Eye,
  FileText,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react";
import {
  aiWorkspaceApi,
  type ResearchSourceAck,
  type ResearchSourceQueryPayload,
} from "@/api/aiWorkspace";
import { operationsApi } from "@/api/operations";
import { settingsApi, type McpToolInfo } from "@/api/settings";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import { AppShell } from "@/components/layout/AppShell";
import {
  ENUM_LABELS,
  PHASE_LABELS,
  QUERY_GUIDES,
  QUERY_LABELS,
  QUERY_PLATFORMS,
  ResearchSourceDataView,
  describeSourceQueryTags,
  formatDataThrough,
  friendlyFieldLabel,
  friendlyToolDescription,
  friendlyToolName,
  platformLabel,
  summarizeSourceResult,
  type PlatformKey,
  type QueryKind,
} from "@/components/research/ResearchSourceViews";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

type StageTab = "data" | "market_report" | "dev_report";

function normalizeTools(raw: unknown): McpToolInfo[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((item): McpToolInfo | null => {
      if (typeof item === "string") return { name: item };
      if (item && typeof item === "object" && "name" in item) {
        const rec = item as Record<string, unknown>;
        return {
          name: String(rec.name ?? ""),
          description: rec.description ? String(rec.description) : undefined,
          inputSchema:
            rec.inputSchema && typeof rec.inputSchema === "object"
              ? (rec.inputSchema as Record<string, unknown>)
              : undefined,
        };
      }
      return null;
    })
    .filter((t): t is McpToolInfo => Boolean(t && t.name));
}

function downloadMarkdown(filename: string, text: string) {
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function ResearchWorkbenchPage() {
  const qc = useQueryClient();
  const title = "市场与商品研究";

  const [selectedId, setSelectedId] = React.useState<number | null>(null);
  const [stage, setStage] = React.useState<StageTab>("data");
  const [newTopic, setNewTopic] = React.useState("");
  const [notice, setNotice] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );

  // Data Acquisition panel state
  const [acquireOpen, setAcquireOpen] = React.useState(true);
  const [acquireTab, setAcquireTab] = React.useState<"platform" | "mcp">("platform");

  // Standard platform query form state (unified with market workbench's latest flow)
  const [qKind, setQKind] = React.useState<QueryKind>("social");
  const [qPlatform, setQPlatform] = React.useState<PlatformKey>(
    QUERY_PLATFORMS.social[0],
  );
  const [qField, setQField] = React.useState<"category_l1" | "category_l2" | "category_l3">(
    "category_l3",
  );
  const [qScope, setQScope] = React.useState("");
  const [qStart, setQStart] = React.useState("");
  const [qEnd, setQEnd] = React.useState("");
  const [qProductId, setQProductId] = React.useState("");
  const [qPage, setQPage] = React.useState("1");
  const [qIncludeDetails, setQIncludeDetails] = React.useState(false);
  const [queryBusy, setQueryBusy] = React.useState(false);
  const [queryProgress, setQueryProgress] = React.useState<string | null>(null);
  const [busySourceId, setBusySourceId] = React.useState<number | null>(null);
  const [viewingSourceId, setViewingSourceId] = React.useState<number | null>(null);
  const [reportDialogType, setReportDialogType] = React.useState<"market" | "consumer" | null>(
    null,
  );
  const [generatingReportType, setGeneratingReportType] = React.useState<
    "market" | "consumer" | null
  >(null);

  // Custom MCP tool query form state
  const [mcpConnId, setMcpConnId] = React.useState<string>("");
  const [mcpTools, setMcpTools] = React.useState<McpToolInfo[]>([]);
  const [mcpLoadingTools, setMcpLoadingTools] = React.useState(false);
  const [mcpSelectedToolName, setMcpSelectedToolName] = React.useState("");
  const [mcpFieldValues, setMcpFieldValues] = React.useState<Record<string, unknown>>({});
  const [mcpJsonText, setMcpJsonText] = React.useState("{}");
  const [mcpJsonDirty, setMcpJsonDirty] = React.useState(false);
  const [mcpShowJson, setMcpShowJson] = React.useState(false);
  const [mcpCallBusy, setMcpCallBusy] = React.useState(false);

  const scopeInputRef = React.useRef<HTMLInputElement | null>(null);
  const productIdInputRef = React.useRef<HTMLInputElement | null>(null);
  const unmountedRef = React.useRef(false);

  React.useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
    };
  }, []);

  // Keep platform valid when query kind changes
  const handleQueryKindChange = (next: QueryKind) => {
    setQKind(next);
    const allowed = QUERY_PLATFORMS[next];
    if (!allowed.includes(qPlatform)) {
      setQPlatform(allowed[0]);
    }
  };

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const listQuery = useQuery({
    queryKey: ["research-list"],
    queryFn: () => aiWorkspaceApi.listResearch("all"),
  });

  const mcpListQuery = useQuery({
    queryKey: ["mcp-connections"],
    queryFn: settingsApi.listMcp,
    staleTime: 30_000,
  });

  const enabledMcpConns = React.useMemo(
    () => (mcpListQuery.data ?? []).filter((c) => c.enabled),
    [mcpListQuery.data],
  );

  React.useEffect(() => {
    const items = listQuery.data;
    if (!items) return;
    if (items.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    if (!items.some((i) => i.id === selectedId)) {
      setSelectedId(items[0].id);
    }
  }, [listQuery.data, selectedId]);

  const detailQuery = useQuery({
    queryKey: ["research-detail", selectedId],
    queryFn: () => aiWorkspaceApi.getResearch(selectedId!),
    enabled: selectedId != null,
  });

  const items = listQuery.data ?? [];
  const detail = detailQuery.data;
  const marketReport = detail?.market_report ?? null;
  const devReport = detail?.dev_report ?? null;

  // 汇总当前研究项目中已查出的全部平台候选类目（含准确层级），供月销量趋势/销量排行一键联动选择
  const discoveredCategories = React.useMemo(() => {
    if (!detail) return [];
    const seen = new Set<string>();
    const list: Array<{
      platform: PlatformKey;
      field: "category_l1" | "category_l2" | "category_l3";
      value: string;
    }> = [];
    detail.tasks.forEach((task, idx) => {
      if (task.kind !== "categories") return;
      const src = (detail.sources[idx] ?? {}) as Record<string, unknown>;
      const data = src.data;
      if (!Array.isArray(data)) return;
      const reqInput = (task.request?.input ?? src.input ?? {}) as Record<string, unknown>;
      const rawField = String(reqInput.field ?? "category_l3");
      const field: "category_l1" | "category_l2" | "category_l3" =
        rawField === "category_l1" || rawField === "category_l2" || rawField === "category_l3"
          ? rawField
          : "category_l3";
      const plat = String(task.platform ?? src.platform ?? "") as PlatformKey;
      for (const row of data as Array<Record<string, unknown>>) {
        const v = row?.value ?? row?.raw_value ?? row?.name ?? row?.label ?? row?.[field];
        if (typeof v !== "string" || !v.trim()) continue;
        const val = v.trim();
        const dedupKey = `${plat}|${field}|${val}`;
        if (seen.has(dedupKey)) continue;
        seen.add(dedupKey);
        list.push({ platform: plat, field, value: val });
      }
    });
    return list;
  }, [detail]);

  const platformCategories = React.useMemo(
    () => discoveredCategories.filter((c) => c.platform === qPlatform),
    [discoveredCategories, qPlatform],
  );

  // Poll async external data task until finished / awaiting_approval / failed
  const waitForTask = React.useCallback(
    async (researchId: number, ack: ResearchSourceAck): Promise<string> => {
      let latest = ack;
      const isPending = (res?: ResearchSourceAck) =>
        Boolean(
          res?.has_task &&
            !res?.can_approve &&
            !res?.error &&
            !["finished", "cancelled"].includes(String(res?.state ?? "")),
        );

      for (let attempt = 1; isPending(latest) && attempt <= 25; attempt++) {
        if (unmountedRef.current) return "采集已在后台继续进行。";
        setQueryProgress(`正在采集数据，请稍候（已等待 ${attempt * 3} 秒）…`);
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (unmountedRef.current) return "采集已在后台继续进行。";
        latest = await aiWorkspaceApi.refreshResearchSource(researchId, latest.id);
      }

      const failed = Boolean(latest?.error && latest.error.code !== "cap_exceeded");
      const taskFailed =
        latest?.completion?.kind === "failed" || latest?.state === "cancelled";

      if (failed || taskFailed) {
        if (latest?.id) {
          await aiWorkspaceApi.deleteResearchSource(researchId, latest.id).catch(() => {});
        }
        await qc.invalidateQueries({ queryKey: ["research-detail", researchId] });
        const reason =
          latest?.error?.message || latest?.error?.code || "外部数据采集失败";
        throw new Error(`查询失败：${reason}（可稍后重试或换个条件）`);
      }

      await qc.invalidateQueries({ queryKey: ["research-detail", researchId] });

      if (latest?.can_approve) {
        return "当前查询数据量较大，请在下方证据条目中点击「继续查询」确认后开始采集。";
      }
      if (isPending(latest)) {
        return "采集耗时较长，仍在后台进行中，稍后可点击下方「查看进度和结果」刷新。";
      }
      return latest?.cached
        ? "相同条件的查询结果已在下方（如需重查可先点击该条目右上角「移除」）。"
        : "查询完成，数据已展示在下方。";
    },
    [qc],
  );

  // Load tools when MCP connection changes
  const loadMcpTools = React.useCallback(async (connIdStr: string) => {
    const id = Number(connIdStr);
    if (!id) {
      setMcpTools([]);
      setMcpSelectedToolName("");
      return;
    }
    setMcpLoadingTools(true);
    setMcpTools([]);
    setMcpSelectedToolName("");
    try {
      const res = await settingsApi.testMcp(id);
      const list = normalizeTools(res.tools);
      setMcpTools(list);
      if (list.length === 0) {
        setNotice({ type: "err", text: "该 MCP 连接暂未返回可用工具" });
      }
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "读取 MCP 工具列表失败",
      });
    } finally {
      setMcpLoadingTools(false);
    }
  }, []);

  const selectedMcpTool = React.useMemo(
    () => mcpTools.find((t) => t.name === mcpSelectedToolName) ?? null,
    [mcpTools, mcpSelectedToolName],
  );

  // Initialize dynamic form defaults when a tool is selected
  React.useEffect(() => {
    if (!selectedMcpTool) {
      setMcpFieldValues({});
      setMcpJsonText("{}");
      setMcpJsonDirty(false);
      return;
    }
    const schema = (selectedMcpTool.inputSchema ?? {}) as Record<string, unknown>;
    const props =
      schema.properties && typeof schema.properties === "object"
        ? (schema.properties as Record<string, Record<string, unknown>>)
        : {};
    const init: Record<string, unknown> = {};
    for (const [key, prop] of Object.entries(props)) {
      if (prop?.default !== undefined) {
        init[key] = prop.default;
      } else if (
        detail?.topic &&
        ["keyword", "keywords", "query", "q"].includes(key.toLowerCase())
      ) {
        const propType = Array.isArray(prop?.type) ? prop.type[0] : prop?.type;
        init[key] = propType === "array" ? [detail.topic] : detail.topic;
      }
    }
    setMcpFieldValues(init);
    setMcpJsonText(JSON.stringify(init, null, 2));
    setMcpJsonDirty(false);
  }, [selectedMcpTool, detail?.topic]);

  const updateDynamicField = (key: string, value: unknown) => {
    setMcpFieldValues((prev) => {
      const next = { ...prev };
      if (value === undefined || value === "") {
        delete next[key];
      } else {
        next[key] = value;
      }
      setMcpJsonText(JSON.stringify(next, null, 2));
      setMcpJsonDirty(false);
      return next;
    });
  };

  // Mutations
  const createMutation = useMutation({
    mutationFn: () => aiWorkspaceApi.createResearch({ topic: newTopic.trim(), kind: "market" }),
    onSuccess: (created) => {
      setNewTopic("");
      setSelectedId(created.id);
      setStage("data");
      setAcquireOpen(true);
      setNotice({ type: "ok", text: `已创建研究主题：${created.topic}` });
      qc.invalidateQueries({ queryKey: ["research-list"] });
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "创建失败" }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => aiWorkspaceApi.deleteResearch(id),
    onSuccess: (_, id) => {
      if (selectedId === id) setSelectedId(null);
      qc.invalidateQueries({ queryKey: ["research-list"] });
    },
  });

  const reportMutation = useMutation({
    mutationFn: ({ id, reportType }: { id: number; reportType: "market" | "consumer" }) => {
      setGeneratingReportType(reportType);
      return aiWorkspaceApi.generateResearchReport(id, reportType);
    },
    onSuccess: (_, vars) => {
      const label = vars.reportType === "consumer" ? "商品开发洞察报告" : "市场趋势与推广报告";
      setNotice({ type: "ok", text: `${label}已生成并保存` });
      setStage(vars.reportType === "consumer" ? "dev_report" : "market_report");
      qc.invalidateQueries({ queryKey: ["research-detail", vars.id] });
      qc.invalidateQueries({ queryKey: ["research-list"] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "报告生成失败",
      }),
    onSettled: () => setGeneratingReportType(null),
  });

  // Submit standard platform query
  const handlePlatformQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail || queryBusy) return;
    setQueryBusy(true);
    setQueryProgress("正在提交平台取数任务…");
    setNotice(null);
    try {
      const payload: ResearchSourceQueryPayload = {
        kind: qKind,
        platform: qPlatform,
        keyword: detail.topic,
      };
      if (["categories", "monthly", "ranking"].includes(qKind)) {
        payload.field = qField;
      }
      if (["monthly", "ranking"].includes(qKind)) {
        if (qScope.trim()) payload.scope = qScope.trim();
        if (qStart.trim()) payload.start = qStart.trim();
        if (qEnd.trim()) payload.end = qEnd.trim();
      }
      if (["detail", "reviews"].includes(qKind) && qProductId.trim()) {
        payload.product_id = qProductId.trim();
      }
      if (["social", "ranking", "reviews"].includes(qKind) && qPage.trim()) {
        payload.page = Math.max(1, Number(qPage) || 1);
      }
      if (qKind === "social" && qIncludeDetails) {
        payload.include_details = true;
      }
      const ack = await aiWorkspaceApi.queryResearchSource(detail.id, payload);
      const msg = await waitForTask(detail.id, ack);
      setNotice({ type: "ok", text: msg });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "平台取数失败",
      });
    } finally {
      setQueryBusy(false);
      setQueryProgress(null);
    }
  };

  // One-click candidate category lookup helper
  const handleLookupCategory = async () => {
    if (!detail || queryBusy) return;
    setQueryBusy(true);
    setQueryProgress("正在查询平台候选类目…");
    setNotice(null);
    try {
      const ack = await aiWorkspaceApi.queryResearchSource(detail.id, {
        kind: "categories",
        platform: qPlatform === "xhs" ? "tmall" : qPlatform,
        keyword: detail.topic,
        field: qField,
      });
      await waitForTask(detail.id, ack);
      setNotice({
        type: "ok",
        text: "已查出候选类目，可直接在下方「已查出的候选类目」中一键点选（自动切换对应层级）。",
      });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "类目候选查询失败",
      });
    } finally {
      setQueryBusy(false);
      setQueryProgress(null);
    }
  };

  // Submit custom MCP tool query
  const handleMcpQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail || !mcpConnId || !selectedMcpTool || mcpCallBusy) return;
    let parsedArgs: Record<string, unknown> = {};
    try {
      const raw = mcpJsonDirty ? mcpJsonText.trim() : JSON.stringify(mcpFieldValues);
      const val = raw ? JSON.parse(raw) : {};
      if (!val || typeof val !== "object" || Array.isArray(val)) {
        throw new Error("调用参数必须为 JSON 对象");
      }
      parsedArgs = val as Record<string, unknown>;
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "JSON 参数格式不正确",
      });
      return;
    }
    setMcpCallBusy(true);
    setNotice(null);
    try {
      await aiWorkspaceApi.queryResearchMcpSource(detail.id, {
        connection_id: Number(mcpConnId),
        tool: selectedMcpTool.name,
        arguments: parsedArgs,
      });
      await qc.invalidateQueries({ queryKey: ["research-detail", detail.id] });
      setNotice({
        type: "ok",
        text: `已调用「${friendlyToolName(selectedMcpTool.name)}」并加入研究资料`,
      });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "MCP 工具调用失败",
      });
    } finally {
      setMcpCallBusy(false);
    }
  };

  const handleApproveSource = async (evidenceId: number) => {
    if (!detail || busySourceId != null) return;
    setBusySourceId(evidenceId);
    setNotice(null);
    try {
      const ack = await aiWorkspaceApi.approveResearchSource(detail.id, evidenceId);
      const msg = await waitForTask(detail.id, ack);
      setNotice({ type: "ok", text: msg });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "确认查询失败",
      });
    } finally {
      setBusySourceId(null);
      setQueryProgress(null);
    }
  };

  const handleRefreshSource = async (evidenceId: number) => {
    if (!detail || busySourceId != null) return;
    setBusySourceId(evidenceId);
    try {
      await aiWorkspaceApi.refreshResearchSource(detail.id, evidenceId);
      await qc.invalidateQueries({ queryKey: ["research-detail", detail.id] });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "刷新进度失败",
      });
    } finally {
      setBusySourceId(null);
    }
  };

  const handleDeleteSource = async (evidenceId: number, label: string) => {
    if (!detail) return;
    if (!window.confirm(`确定从当前研究项目移除「${label}」吗？`)) return;
    setBusySourceId(evidenceId);
    try {
      await aiWorkspaceApi.deleteResearchSource(detail.id, evidenceId);
      await qc.invalidateQueries({ queryKey: ["research-detail", detail.id] });
    } catch (err) {
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "移除失败",
      });
    } finally {
      setBusySourceId(null);
    }
  };

  const handleSelectCategoryFromTable = (
    plat: PlatformKey,
    field: string,
    value: string,
  ) => {
    setAcquireOpen(true);
    setAcquireTab("platform");
    const targetKind: QueryKind = qKind === "ranking" ? "ranking" : "monthly";
    setQKind(targetKind);
    const nextPlat = QUERY_PLATFORMS[targetKind].includes(plat) ? plat : "tmall";
    setQPlatform(nextPlat);
    const nextField: "category_l1" | "category_l2" | "category_l3" =
      field === "category_l1" || field === "category_l2" || field === "category_l3"
        ? field
        : "category_l3";
    setQField(nextField);
    setQScope(value);
    setNotice({
      type: "ok",
      text: `已自动切换为「${platformLabel(nextPlat)} · ${ENUM_LABELS[nextField]}：${value}」，点击「开始查询数据」即可查询。`,
    });
    setTimeout(() => scopeInputRef.current?.focus(), 50);
  };

  const handleInspectProductFromTable = (plat: PlatformKey, productId: string) => {
    setAcquireOpen(true);
    setAcquireTab("platform");
    setQKind("detail");
    setQPlatform(QUERY_PLATFORMS.detail.includes(plat) ? plat : "tmall");
    setQProductId(productId);
    setTimeout(() => productIdInputRef.current?.focus(), 50);
  };

  const handleInspectReviewsFromTable = (plat: PlatformKey, productId: string) => {
    setAcquireOpen(true);
    setAcquireTab("platform");
    setQKind("reviews");
    setQPlatform(QUERY_PLATFORMS.reviews.includes(plat) ? plat : "tmall");
    setQProductId(productId);
    setNotice({
      type: "ok",
      text: `已填入商品 ID「${productId}」，点击「开始查询数据」即可采集买家评价。`,
    });
    setTimeout(() => productIdInputRef.current?.focus(), 50);
  };

  const handleExportReport = (reportType: "market" | "consumer") => {
    if (!detail) return;
    const target = reportType === "consumer" ? devReport : marketReport;
    if (!target?.report) return;
    const dist = target.distribution ?? [];
    const extra = dist.length
      ? "\n\n## 样本主题统计\n" +
        dist
          .map(
            (r) =>
              `- ${r.group} · ${r.label} · 覆盖 ${r.count}/${r.sample} 个样本（${(r.share * 100).toFixed(1)}%）`,
          )
          .join("\n")
      : "";
    const suffix = reportType === "consumer" ? "商品开发洞察报告" : "市场趋势与推广报告";
    downloadMarkdown(`${detail.topic}-${suffix}.md`, target.report + extra);
  };

  const schemaProps = React.useMemo(() => {
    const schema = (selectedMcpTool?.inputSchema ?? {}) as Record<string, unknown>;
    const props =
      schema.properties && typeof schema.properties === "object"
        ? (schema.properties as Record<string, Record<string, unknown>>)
        : {};
    const requiredSet = new Set(
      Array.isArray(schema.required) ? (schema.required as string[]) : [],
    );
    return { entries: Object.entries(props), requiredSet };
  }, [selectedMcpTool]);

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
            placeholder="输入研究主题，如「桌面便携风扇」「火锅底料」…"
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

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[240px_minmax(0,1fr)]">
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
                  onClick={() => {
                    setSelectedId(item.id);
                    setStage("data");
                  }}
                  className={cn(
                    "group flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors cursor-pointer",
                    selectedId === item.id
                      ? "bg-surface-subtle font-medium text-foreground"
                      : "text-muted-foreground hover:bg-surface-hover/60 hover:text-foreground",
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <i
                        className={cn(
                          "h-1.5 w-1.5 shrink-0 rounded-full",
                          item.has_report ? "bg-success" : "bg-border-strong",
                        )}
                      />
                      <span className="truncate">{item.topic}</span>
                    </div>
                  </div>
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
              {/* Project Header & 3-Tab Switcher (Unified Data + Market Report + Dev Report) */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle pb-4">
                <div>
                  <h2 className="text-lg font-semibold tracking-tight text-foreground">
                    {detail.topic}
                  </h2>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    已采集证据 {detail.tasks.length} 项
                    {marketReport?.updated_at
                      ? ` · 市场趋势报告更新于 ${new Date(marketReport.updated_at).toLocaleString("zh-CN")}`
                      : ""}
                    {devReport?.updated_at
                      ? ` · 商品开发报告更新于 ${new Date(devReport.updated_at).toLocaleString("zh-CN")}`
                      : ""}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground/90">
                    一次采集全平台数据，可分别生成「市场趋势与推广报告」和「商品开发洞察报告（含样本主题统计）」，无需重复采集。
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {/* 3-Tab Switcher */}
                  <div className="inline-flex rounded-lg border border-border-subtle bg-surface-subtle/60 p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setStage("data")}
                      className={cn(
                        "rounded-md px-2.5 py-1 transition-colors cursor-pointer whitespace-nowrap",
                        stage === "data"
                          ? "bg-surface font-medium text-foreground shadow-2xs"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      数据采集与证据（{detail.tasks.length}）
                    </button>
                    <button
                      type="button"
                      onClick={() => setStage("market_report")}
                      className={cn(
                        "rounded-md px-2.5 py-1 transition-colors cursor-pointer whitespace-nowrap",
                        stage === "market_report"
                          ? "bg-surface font-medium text-foreground shadow-2xs"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      市场趋势报告{marketReport?.report ? " · 已保存" : ""}
                    </button>
                    <button
                      type="button"
                      onClick={() => setStage("dev_report")}
                      className={cn(
                        "rounded-md px-2.5 py-1 transition-colors cursor-pointer whitespace-nowrap",
                        stage === "dev_report"
                          ? "bg-surface font-medium text-foreground shadow-2xs"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      商品开发报告{devReport?.report ? " · 已保存" : ""}
                    </button>
                  </div>
                </div>
              </div>

              {stage === "data" ? (
                <div className="space-y-6">
                  {/* Collapsible Borderless Data Acquisition Section */}
                  <div className="border-b border-border-subtle pb-6">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-5 border-b border-transparent">
                        <button
                          type="button"
                          onClick={() => {
                            setAcquireOpen(true);
                            setAcquireTab("platform");
                          }}
                          className={cn(
                            "inline-flex items-center gap-1.5 pb-1.5 text-sm font-medium transition-colors cursor-pointer border-b-2",
                            acquireOpen && acquireTab === "platform"
                              ? "border-foreground text-foreground"
                              : "border-transparent text-muted-foreground hover:text-foreground",
                          )}
                        >
                          <Database className="h-3.5 w-3.5" />
                          标准平台取数
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setAcquireOpen(true);
                            setAcquireTab("mcp");
                          }}
                          className={cn(
                            "inline-flex items-center gap-1.5 pb-1.5 text-sm font-medium transition-colors cursor-pointer border-b-2",
                            acquireOpen && acquireTab === "mcp"
                              ? "border-foreground text-foreground"
                              : "border-transparent text-muted-foreground hover:text-foreground",
                          )}
                        >
                          <Wrench className="h-3.5 w-3.5" />
                          自定义 MCP 工具取数
                        </button>
                      </div>

                      <button
                        type="button"
                        onClick={() => setAcquireOpen((v) => !v)}
                        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                      >
                        {acquireOpen ? (
                          <>
                            收起取数面板 <ChevronUp className="h-3.5 w-3.5" />
                          </>
                        ) : (
                          <>
                            展开取数面板 <ChevronDown className="h-3.5 w-3.5" />
                          </>
                        )}
                      </button>
                    </div>

                    {acquireOpen && acquireTab === "platform" && (
                      <form onSubmit={handlePlatformQuery} className="mt-4 space-y-4">
                        <p className="text-xs text-muted-foreground">{QUERY_GUIDES[qKind]}</p>

                        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
                          <div className="space-y-1">
                            <label className="text-xs font-medium text-foreground-secondary">
                              查询维度
                            </label>
                            <select
                              value={qKind}
                              onChange={(e) => handleQueryKindChange(e.target.value as QueryKind)}
                              className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                            >
                              {(Object.keys(QUERY_LABELS) as QueryKind[]).map((k) => (
                                <option key={k} value={k}>
                                  {QUERY_LABELS[k]}
                                </option>
                              ))}
                            </select>
                          </div>

                          <div className="space-y-1">
                            <label className="text-xs font-medium text-foreground-secondary">
                              目标平台
                            </label>
                            <select
                              value={qPlatform}
                              onChange={(e) => setQPlatform(e.target.value as PlatformKey)}
                              className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                            >
                              {QUERY_PLATFORMS[qKind].map((p) => (
                                <option key={p} value={p}>
                                  {platformLabel(p)}
                                </option>
                              ))}
                            </select>
                          </div>

                          {["categories", "monthly", "ranking"].includes(qKind) && (
                            <div className="space-y-1">
                              <label className="text-xs font-medium text-foreground-secondary">
                                类目层级
                              </label>
                              <select
                                value={qField}
                                onChange={(e) =>
                                  setQField(
                                    e.target.value as
                                      | "category_l1"
                                      | "category_l2"
                                      | "category_l3",
                                  )
                                }
                                className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                              >
                                <option value="category_l3">三级类目</option>
                                <option value="category_l2">二级类目</option>
                                <option value="category_l1">一级类目</option>
                              </select>
                            </div>
                          )}

                          {["monthly", "ranking"].includes(qKind) && (
                            <div className="space-y-1 sm:col-span-2 lg:col-span-1">
                              <label className="text-xs font-medium text-foreground-secondary">
                                类目名称（精确匹配）
                              </label>
                              <div className="flex gap-1.5">
                                <input
                                  ref={scopeInputRef}
                                  value={qScope}
                                  onChange={(e) => {
                                    const nextVal = e.target.value;
                                    setQScope(nextVal);
                                    const matched = platformCategories.find(
                                      (c) => c.value === nextVal.trim(),
                                    );
                                    if (matched && matched.field !== qField) {
                                      setQField(matched.field);
                                    }
                                  }}
                                  placeholder="留空或先查候选类目"
                                  className="h-9 min-w-0 flex-1 rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                />
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  className="h-9 shrink-0 px-2.5"
                                  disabled={queryBusy}
                                  onClick={handleLookupCategory}
                                  title="先查询平台准确的类目名称"
                                >
                                  <Search className="h-3 w-3" />
                                  查类目
                                </Button>
                              </div>
                            </div>
                          )}

                          {["monthly", "ranking"].includes(qKind) && (
                            <>
                              <div className="space-y-1">
                                <label className="text-xs font-medium text-foreground-secondary">
                                  起始月份（可选）
                                </label>
                                <input
                                  type="month"
                                  value={qStart}
                                  onChange={(e) => setQStart(e.target.value)}
                                  className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                />
                              </div>
                              <div className="space-y-1">
                                <label className="text-xs font-medium text-foreground-secondary">
                                  结束月份（可选）
                                </label>
                                <input
                                  type="month"
                                  value={qEnd}
                                  onChange={(e) => setQEnd(e.target.value)}
                                  className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                />
                              </div>
                            </>
                          )}

                          {["detail", "reviews"].includes(qKind) && (
                            <div className="space-y-1 sm:col-span-2">
                              <label className="text-xs font-medium text-foreground-secondary">
                                商品编号（ID）
                              </label>
                              <input
                                ref={productIdInputRef}
                                value={qProductId}
                                onChange={(e) => setQProductId(e.target.value)}
                                placeholder="可从「销量排行」结果中一键填入"
                                className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-xs outline-none focus:border-foreground"
                              />
                            </div>
                          )}

                          {["social", "reviews"].includes(qKind) && (
                            <div className="space-y-1">
                              <label className="text-xs font-medium text-foreground-secondary">
                                页码
                              </label>
                              <input
                                type="number"
                                min={1}
                                max={100}
                                value={qPage}
                                onChange={(e) => setQPage(e.target.value)}
                                className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                              />
                            </div>
                          )}
                        </div>

                        {["monthly", "ranking"].includes(qKind) &&
                          platformCategories.length > 0 && (
                            <div className="rounded-lg border border-border-subtle bg-surface/70 px-3 py-2.5 space-y-2">
                              <div className="text-xs text-muted-foreground">
                                已查出的{platformLabel(qPlatform)}候选类目（点击直接填入并自动切换对应类目层级）：
                              </div>
                              <div className="flex flex-wrap gap-1.5">
                                {platformCategories.map((cat) => {
                                  const active =
                                    qScope.trim() === cat.value && qField === cat.field;
                                  const shortLevel =
                                    cat.field === "category_l1"
                                      ? "一级"
                                      : cat.field === "category_l2"
                                        ? "二级"
                                        : "三级";
                                  return (
                                    <button
                                      key={`${cat.field}-${cat.value}`}
                                      type="button"
                                      onClick={() => {
                                        setQField(cat.field);
                                        setQScope(cat.value);
                                      }}
                                      className={cn(
                                        "inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors cursor-pointer",
                                        active
                                          ? "border-foreground bg-foreground text-background font-medium"
                                          : "border-border bg-surface text-foreground hover:bg-surface-hover",
                                      )}
                                    >
                                      <span
                                        className={cn(
                                          "text-[11px]",
                                          active
                                            ? "opacity-80"
                                            : "text-muted-foreground",
                                        )}
                                      >
                                        {shortLevel}
                                      </span>
                                      <span>{cat.value}</span>
                                    </button>
                                  );
                                })}
                              </div>
                            </div>
                          )}

                        {qKind === "social" && (
                          <label className="inline-flex items-center gap-2 text-xs text-foreground-secondary cursor-pointer">
                            <input
                              type="checkbox"
                              checked={qIncludeDetails}
                              onChange={(e) => setQIncludeDetails(e.target.checked)}
                              className="h-3.5 w-3.5 rounded border-border"
                            />
                            同时采集帖子详情与首层评论（内容更丰富，耗时稍长）
                          </label>
                        )}

                        <div className="flex flex-wrap items-center gap-3">
                          <Button type="submit" size="sm" disabled={queryBusy}>
                            {queryBusy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Play className="h-3.5 w-3.5" />
                            )}
                            {queryBusy ? "采集中…" : "开始查询数据"}
                          </Button>
                          {queryProgress && (
                            <span className="text-xs text-muted-foreground">{queryProgress}</span>
                          )}
                        </div>
                      </form>
                    )}

                    {acquireOpen && acquireTab === "mcp" && (
                      <form onSubmit={handleMcpQuery} className="mt-4 space-y-4">
                        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                          <div className="space-y-1">
                            <label className="text-xs font-medium text-foreground-secondary">
                              已启用的 MCP 连接
                            </label>
                            <div className="flex gap-1.5">
                              <select
                                value={mcpConnId}
                                onChange={(e) => {
                                  const next = e.target.value;
                                  setMcpConnId(next);
                                  void loadMcpTools(next);
                                }}
                                className="h-9 min-w-0 flex-1 rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                              >
                                <option value="">
                                  {enabledMcpConns.length
                                    ? "请选择 MCP 连接…"
                                    : "暂无已启用的 MCP 连接（请先在 MCP 对接页启用）"}
                                </option>
                                {enabledMcpConns.map((c) => (
                                  <option key={c.id} value={String(c.id)}>
                                    {c.name}
                                  </option>
                                ))}
                              </select>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-9 shrink-0"
                                disabled={!mcpConnId || mcpLoadingTools}
                                onClick={() => void loadMcpTools(mcpConnId)}
                              >
                                <RefreshCw
                                  className={cn(
                                    "h-3 w-3",
                                    mcpLoadingTools && "animate-spin",
                                  )}
                                />
                                拉取工具
                              </Button>
                            </div>
                          </div>

                          <div className="space-y-1">
                            <label className="text-xs font-medium text-foreground-secondary">
                              选择查询工具
                            </label>
                            <select
                              value={mcpSelectedToolName}
                              disabled={mcpTools.length === 0 || mcpLoadingTools}
                              onChange={(e) => setMcpSelectedToolName(e.target.value)}
                              className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground disabled:opacity-50"
                            >
                              <option value="">
                                {mcpLoadingTools
                                  ? "正在读取可用工具…"
                                  : mcpTools.length
                                    ? `请选择工具（共 ${mcpTools.length} 项）`
                                    : "请先选择数据源连接"}
                              </option>
                              {mcpTools.map((t) => {
                                const cnName = friendlyToolName(t.name, t.description);
                                const label =
                                  cnName === t.name ? t.name : `${cnName}（${t.name}）`;
                                return (
                                  <option key={t.name} value={t.name}>
                                    {label}
                                  </option>
                                );
                              })}
                            </select>
                          </div>
                        </div>

                        {selectedMcpTool && (
                          <div className="space-y-4 border-t border-border-subtle pt-4">
                            <p className="text-xs leading-relaxed text-muted-foreground">
                              {friendlyToolDescription(
                                selectedMcpTool.name,
                                selectedMcpTool.description,
                              )}
                            </p>

                            {/* Schema-driven dynamic fields */}
                            {schemaProps.entries.length === 0 ? (
                              <p className="text-xs text-muted-foreground">
                                该工具无需填写额外条件，直接点击下方按钮即可查询。
                              </p>
                            ) : (
                              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                                {schemaProps.entries.map(([key, prop]) => {
                                  const isReq = schemaProps.requiredSet.has(key);
                                  const labelText =
                                    friendlyFieldLabel(key, prop) + (isReq ? " *" : "");
                                  const rawType = prop?.type;
                                  const types = Array.isArray(rawType)
                                    ? (rawType as string[])
                                    : [String(rawType || "string")];
                                  const primaryType =
                                    types.find((t) => t !== "null") || "string";
                                  const enumVals = Array.isArray(prop?.enum)
                                    ? (prop.enum as unknown[])
                                    : null;
                                  const currentVal = mcpFieldValues[key];

                                  if (primaryType === "boolean") {
                                    return (
                                      <label
                                        key={key}
                                        className="sm:col-span-2 inline-flex items-center gap-2 text-xs text-foreground-secondary cursor-pointer"
                                      >
                                        <input
                                          type="checkbox"
                                          checked={Boolean(currentVal)}
                                          onChange={(e) =>
                                            updateDynamicField(key, e.target.checked)
                                          }
                                          className="h-3.5 w-3.5 rounded border-border"
                                        />
                                        {labelText}
                                      </label>
                                    );
                                  }

                                  return (
                                    <div
                                      key={key}
                                      className={cn(
                                        "space-y-1",
                                        (primaryType === "object" ||
                                          primaryType === "array") &&
                                          "sm:col-span-2",
                                      )}
                                    >
                                      <label className="text-xs font-medium text-foreground-secondary">
                                        {labelText}
                                      </label>
                                      {enumVals ? (
                                        <select
                                          value={currentVal == null ? "" : String(currentVal)}
                                          onChange={(e) => {
                                            const v = e.target.value;
                                            updateDynamicField(
                                              key,
                                              v === ""
                                                ? undefined
                                                : primaryType === "integer" ||
                                                    primaryType === "number"
                                                  ? Number(v)
                                                  : v,
                                            );
                                          }}
                                          className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                        >
                                          {!isReq && <option value="">不指定</option>}
                                          {enumVals.map((ev) => (
                                            <option key={String(ev)} value={String(ev)}>
                                              {ENUM_LABELS[String(ev)] || String(ev)}
                                            </option>
                                          ))}
                                        </select>
                                      ) : primaryType === "integer" ||
                                        primaryType === "number" ? (
                                        <input
                                          type="number"
                                          step={primaryType === "integer" ? "1" : "any"}
                                          value={currentVal == null ? "" : String(currentVal)}
                                          onChange={(e) =>
                                            updateDynamicField(
                                              key,
                                              e.target.value === ""
                                                ? undefined
                                                : Number(e.target.value),
                                            )
                                          }
                                          placeholder={
                                            typeof prop?.description === "string"
                                              ? prop.description
                                              : "请输入数字"
                                          }
                                          className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                        />
                                      ) : primaryType === "array" ||
                                        primaryType === "object" ? (
                                        <textarea
                                          rows={2}
                                          value={
                                            currentVal == null
                                              ? ""
                                              : typeof currentVal === "string"
                                                ? currentVal
                                                : JSON.stringify(currentVal)
                                          }
                                          onChange={(e) => {
                                            const raw = e.target.value;
                                            if (!raw.trim()) {
                                              updateDynamicField(key, undefined);
                                              return;
                                            }
                                            try {
                                              updateDynamicField(key, JSON.parse(raw));
                                            } catch {
                                              updateDynamicField(
                                                key,
                                                primaryType === "array"
                                                  ? raw
                                                      .split(/[,，\n]+/)
                                                      .map((s) => s.trim())
                                                      .filter(Boolean)
                                                  : raw,
                                              );
                                            }
                                          }}
                                          placeholder={
                                            primaryType === "array"
                                              ? "多个值可用逗号分隔（或填写 JSON 数组）"
                                              : "可选：填写 JSON 对象，留空则不传"
                                          }
                                          className="w-full rounded-lg border border-border bg-surface p-2 font-mono text-xs outline-none focus:border-foreground"
                                        />
                                      ) : (
                                        <input
                                          type="text"
                                          value={currentVal == null ? "" : String(currentVal)}
                                          onChange={(e) =>
                                            updateDynamicField(key, e.target.value)
                                          }
                                          placeholder={
                                            typeof prop?.description === "string"
                                              ? prop.description
                                              : `请输入${friendlyFieldLabel(key, prop)}`
                                          }
                                          className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-xs outline-none focus:border-foreground"
                                        />
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {/* Toggleable Raw JSON Arguments */}
                            <div>
                              <button
                                type="button"
                                onClick={() => setMcpShowJson((v) => !v)}
                                className="text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                              >
                                {mcpShowJson ? "隐藏原始 JSON 参数" : "高级：查看 / 编辑原始 JSON 参数"}
                              </button>
                              {mcpShowJson && (
                                <textarea
                                  rows={4}
                                  value={mcpJsonText}
                                  onChange={(e) => {
                                    setMcpJsonText(e.target.value);
                                    setMcpJsonDirty(true);
                                  }}
                                  className="mt-2 w-full rounded-lg border border-border bg-surface p-2.5 font-mono text-xs outline-none focus:border-foreground"
                                />
                              )}
                            </div>

                            <Button type="submit" size="sm" disabled={mcpCallBusy}>
                              {mcpCallBusy ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Play className="h-3.5 w-3.5" />
                              )}
                              {mcpCallBusy ? "调用中…" : "调用并加入研究资料"}
                            </Button>
                          </div>
                        )}
                      </form>
                    )}
                  </div>

                  {/* Collected Evidence List (compact rows; click to view data in popup dialog) */}
                  <div className="space-y-3">
                    {detail.tasks.length === 0 ? (
                      <div className="rounded-lg border border-dashed border-border py-10 text-center text-xs text-muted-foreground">
                        尚未添加数据来源。可在上方使用「标准平台取数」或「自定义 MCP 工具取数」采集证据。
                      </div>
                    ) : (
                      detail.tasks.map((task, idx) => {
                        const source = (detail.sources[idx] ?? {}) as Record<
                          string,
                          unknown
                        >;
                        const srcInfo = (source.source ?? {}) as Record<string, unknown>;
                        const srcMeta = (source.meta ?? {}) as Record<string, unknown>;
                        const srcErr = source.error as
                          | { code?: string; message?: string }
                          | undefined;
                        const { hasData, summaryText } = summarizeSourceResult(source);

                        const cardTitle =
                          source.kind === "mcp"
                            ? `${String(srcInfo.name ?? "MCP")} · ${friendlyToolName(String(srcInfo.tool ?? ""))}`
                            : `${platformLabel(task.platform)} · ${QUERY_LABELS[task.kind as QueryKind] || task.kind}`;
                        const queryTags = describeSourceQueryTags(
                          String(source.kind ?? task.kind ?? ""),
                          task.request,
                          source,
                        );
                        const isPendingTask =
                          task.has_task &&
                          !["finished", "cancelled"].includes(String(task.state ?? ""));

                        const dataThroughText = formatDataThrough(srcMeta.data_through);
                        const metaParts = [
                          task.state ? PHASE_LABELS[task.state] || task.state : null,
                          summaryText ||
                            (!isPendingTask && !srcErr && task.state === "finished"
                              ? "暂无匹配数据"
                              : null),
                          dataThroughText ? `平台数据最新至 ${dataThroughText}` : null,
                        ].filter(Boolean);

                        const showError =
                          Boolean(srcErr) &&
                          (!hasData || (srcErr?.code === "cap_exceeded" && task.can_approve));

                        return (
                          <article
                            key={task.id}
                            className="rounded-xl border border-border-subtle bg-surface-subtle/30 px-4 py-3.5 transition-colors hover:border-border space-y-2.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="min-w-0">
                                <div className="flex flex-wrap items-center gap-2">
                                  <h3 className="text-sm font-semibold text-foreground">
                                    {cardTitle}
                                  </h3>
                                  {queryTags.map((tag, ti) => (
                                    <span
                                      key={ti}
                                      className="inline-flex items-center rounded-md border border-border-subtle bg-surface px-2 py-0.5 text-xs font-normal text-foreground-secondary"
                                    >
                                      {tag}
                                    </span>
                                  ))}
                                </div>
                                {metaParts.length > 0 && (
                                  <p className="mt-1 text-xs text-muted-foreground">
                                    {metaParts.join(" · ")}
                                  </p>
                                )}
                              </div>
                              <div className="flex flex-wrap items-center gap-1.5">
                                {task.has_result && !isPendingTask && !task.can_approve && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setViewingSourceId(task.id)}
                                  >
                                    <Eye className="h-3.5 w-3.5" />
                                    查看采集结果
                                  </Button>
                                )}
                                {task.can_approve && (
                                  <Button
                                    size="sm"
                                    disabled={busySourceId === task.id}
                                    onClick={() => handleApproveSource(task.id)}
                                  >
                                    <Check className="h-3.5 w-3.5" />
                                    {busySourceId === task.id ? "执行中…" : "继续查询"}
                                  </Button>
                                )}
                                {!task.can_approve && isPendingTask && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    disabled={busySourceId === task.id}
                                    onClick={() => handleRefreshSource(task.id)}
                                  >
                                    <RefreshCw
                                      className={cn(
                                        "h-3.5 w-3.5",
                                        busySourceId === task.id && "animate-spin",
                                      )}
                                    />
                                    查看进度和结果
                                  </Button>
                                )}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="hover:text-danger"
                                  disabled={busySourceId === task.id}
                                  onClick={() => handleDeleteSource(task.id, cardTitle)}
                                >
                                  <Trash2 className="h-3 w-3" />
                                  移除
                                </Button>
                              </div>
                            </div>

                            {showError && srcErr && (
                              <p
                                className={cn(
                                  "text-xs",
                                  srcErr.code === "cap_exceeded"
                                    ? "text-muted-foreground"
                                    : "text-danger",
                                )}
                              >
                                {srcErr.code === "cap_exceeded"
                                  ? "当前查询数据量较大，采集耗时可能较长，是否继续查询？"
                                  : srcErr.message || srcErr.code || "取数失败"}
                              </p>
                            )}
                          </article>
                        );
                      })
                    )}
                  </div>
                </div>
              ) : (() => {
                /* Stage 2 & 3: Dedicated Market Trend Report OR Product Development Insight Report */
                const activeType: "market" | "consumer" =
                  stage === "dev_report" ? "consumer" : "market";
                const activeReport = activeType === "consumer" ? devReport : marketReport;
                const isBusyThis =
                  reportMutation.isPending && generatingReportType === activeType;
                const reportTitle =
                  activeType === "consumer"
                    ? `${detail.topic} · 商品开发洞察报告`
                    : `${detail.topic} · 市场趋势与推广报告`;
                const reportSubtitle =
                  activeType === "consumer"
                    ? "基于商品属性、买家评价、社媒讨论与自定义资料，拆解卖点、规格工艺、差评痛点与五维主题占比"
                    : "基于各平台月销量趋势、热销排行价格带与社媒声量，输出市场机会、推广优先级与选词建议";

                return (
                  <div className="space-y-6">
                    {!activeReport?.report ? (
                      <div className="rounded-lg border border-dashed border-border py-14 px-6 text-center space-y-3">
                        <p className="text-sm font-medium text-foreground">{reportTitle}</p>
                        <p className="mx-auto max-w-xl text-xs text-muted-foreground">
                          {reportSubtitle}。请先在「数据采集与证据」中采集至少一条数据，再点击下方按钮生成。
                        </p>
                        <Button
                          size="sm"
                          disabled={reportMutation.isPending}
                          onClick={() =>
                            reportMutation.mutate({ id: detail.id, reportType: activeType })
                          }
                        >
                          {isBusyThis ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Sparkles className="h-3.5 w-3.5" />
                          )}
                          {isBusyThis
                            ? "生成报告中…"
                            : activeType === "consumer"
                              ? "立即生成商品开发洞察报告"
                              : "立即生成市场趋势与推广报告"}
                        </Button>
                      </div>
                    ) : (
                      <div className="rounded-xl border border-border bg-surface-subtle/35 p-5 space-y-5">
                        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle pb-4">
                          <div className="flex items-center gap-2.5">
                            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-foreground/8 text-foreground">
                              <FileText className="h-4 w-4" />
                            </span>
                            <div>
                              <div className="text-sm font-semibold text-foreground">
                                {reportTitle}
                              </div>
                              <div className="mt-0.5 text-xs text-muted-foreground">
                                {activeReport.updated_at
                                  ? `更新于 ${new Date(activeReport.updated_at).toLocaleString("zh-CN")} · `
                                  : ""}
                                {reportSubtitle}
                              </div>
                            </div>
                          </div>
                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              size="sm"
                              disabled={reportMutation.isPending}
                              onClick={() =>
                                reportMutation.mutate({ id: detail.id, reportType: activeType })
                              }
                            >
                              {isBusyThis ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Sparkles className="h-3.5 w-3.5" />
                              )}
                              {isBusyThis ? "重新生成中…" : "重新生成"}
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setReportDialogType(activeType)}
                            >
                              <Eye className="h-3.5 w-3.5" />
                              全屏窗口阅读
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleExportReport(activeType)}
                            >
                              <Download className="h-3.5 w-3.5" />
                              导出报告 (.md)
                            </Button>
                          </div>
                        </div>

                        <div className="rounded-lg bg-surface p-5 border border-border-subtle">
                          <MarkdownContent content={activeReport.report} />
                        </div>

                        {activeReport.distribution &&
                          activeReport.distribution.length > 0 && (
                            <div className="rounded-lg bg-surface p-4 border border-border-subtle">
                              <h3 className="mb-3 text-xs font-semibold text-foreground">
                                样本主题统计（五维覆盖占比）
                              </h3>
                              <div className="overflow-x-auto">
                                <table className="w-full border-collapse text-xs">
                                  <thead>
                                    <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
                                      <th className="py-2 pr-4 text-left font-medium">维度</th>
                                      <th className="py-2 px-3 text-left font-medium">主题</th>
                                      <th className="py-2 px-3 text-right font-medium">覆盖样本</th>
                                      <th className="py-2 pl-3 text-right font-medium">占样本比</th>
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-border-subtle">
                                    {activeReport.distribution.map((row, idx) => (
                                      <tr key={idx}>
                                        <td className="py-2 pr-4 text-foreground whitespace-nowrap">
                                          {row.group}
                                        </td>
                                        <td className="py-2 px-3 text-foreground">{row.label}</td>
                                        <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                                          {row.count}/{row.sample}
                                        </td>
                                        <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                                          {(row.share * 100).toFixed(1)}%
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          )}
                      </div>
                    )}
                  </div>
                );
              })()}
            </>
          )}
        </section>
      </div>

      {/* Evidence Source Detail Dialog (keep Dialog mounted so Radix cleanly releases body pointer-events & scroll lock) */}
      {(() => {
        const idx =
          detail && viewingSourceId != null
            ? detail.tasks.findIndex((t) => t.id === viewingSourceId)
            : -1;
        const task = idx >= 0 && detail ? detail.tasks[idx] : null;
        const source =
          idx >= 0 && detail
            ? ((detail.sources[idx] ?? {}) as Record<string, unknown>)
            : null;
        const srcInfo = ((source?.source ?? {}) as Record<string, unknown>);
        const dialogTitle =
          task && source
            ? source.kind === "mcp"
              ? `${String(srcInfo.name ?? "MCP")} · ${friendlyToolName(String(srcInfo.tool ?? ""))}`
              : `${platformLabel(task.platform)} · ${QUERY_LABELS[task.kind as QueryKind] || task.kind}`
            : "";
        const dialogTags =
          task && source
            ? describeSourceQueryTags(
                String(source.kind ?? task.kind ?? ""),
                task.request,
                source,
              )
            : [];
        const isOpen = Boolean(detail && task && source);
        return (
          <Dialog
            open={isOpen}
            onOpenChange={(open) => {
              if (!open) setViewingSourceId(null);
            }}
          >
            {isOpen && detail && task && source && (
              <DialogContent className="max-w-4xl max-h-[85vh] flex flex-col">
                <DialogHeader>
                  <div className="flex items-center justify-between gap-3 pr-6">
                    <div>
                      <DialogTitle>
                        {dialogTitle}
                        {dialogTags.length > 0 ? `（${dialogTags.join(" · ")}）` : ""}
                      </DialogTitle>
                      <DialogDescription>
                        采集结果明细（点击下方操作可直接联动回填到查询条件）
                      </DialogDescription>
                    </div>
                    {task.has_result && (
                      <a
                        href={`/api/research/${detail.id}/sources/${task.id}/raw`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs text-muted-foreground hover:bg-surface-hover hover:text-foreground"
                      >
                        原始数据
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </DialogHeader>
                <div className="min-h-0 flex-1 overflow-y-auto border-t border-border-subtle pt-4 pr-1">
                  <ResearchSourceDataView
                    source={source}
                    taskRequest={task.request}
                    onSelectCategory={(p, f, v) => {
                      handleSelectCategoryFromTable(p, f, v);
                      setViewingSourceId(null);
                    }}
                    onInspectProduct={(p, pid) => {
                      handleInspectProductFromTable(p, pid);
                      setViewingSourceId(null);
                    }}
                    onInspectReviews={(p, pid) => {
                      handleInspectReviewsFromTable(p, pid);
                      setViewingSourceId(null);
                    }}
                  />
                </div>
              </DialogContent>
            )}
          </Dialog>
        );
      })()}

      {/* Research Analysis Report Dialog (keep Dialog mounted so Radix cleanly releases body pointer-events & scroll lock) */}
      {(() => {
        const dialogReport =
          reportDialogType && detail
            ? reportDialogType === "consumer"
              ? devReport
              : marketReport
            : null;
        const isOpen = Boolean(reportDialogType && detail && dialogReport?.report);
        const dialogLabel =
          reportDialogType === "consumer" ? "商品开发洞察报告" : "市场趋势与推广报告";
        return (
          <Dialog
            open={isOpen}
            onOpenChange={(open) => {
              if (!open) setReportDialogType(null);
            }}
          >
            {isOpen && detail && reportDialogType && dialogReport?.report && (
              <DialogContent className="max-w-4xl max-h-[88vh] flex flex-col">
                <DialogHeader>
                  <div className="flex items-center justify-between gap-3 pr-6">
                    <div>
                      <DialogTitle>
                        {detail.topic} · {dialogLabel}
                      </DialogTitle>
                      <DialogDescription>
                        基于本项目已采集的全部证据生成的深度分析报告
                      </DialogDescription>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => handleExportReport(reportDialogType)}
                    >
                      <Download className="h-3.5 w-3.5" />
                      导出 (.md)
                    </Button>
                  </div>
                </DialogHeader>
                <div className="min-h-0 flex-1 space-y-6 overflow-y-auto border-t border-border-subtle pt-4 pr-1">
                  <MarkdownContent content={dialogReport.report} />
                  {dialogReport.distribution && dialogReport.distribution.length > 0 && (
                    <div className="border-t border-border-subtle pt-5">
                      <h3 className="mb-3 text-xs font-semibold text-foreground">
                        样本主题统计（五维覆盖占比）
                      </h3>
                      <div className="overflow-x-auto">
                        <table className="w-full border-collapse text-xs">
                          <thead>
                            <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
                              <th className="py-2 pr-4 text-left font-medium">维度</th>
                              <th className="py-2 px-3 text-left font-medium">主题</th>
                              <th className="py-2 px-3 text-right font-medium">覆盖样本</th>
                              <th className="py-2 pl-3 text-right font-medium">占样本比</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border-subtle">
                            {dialogReport.distribution.map((row, idx) => (
                              <tr key={idx}>
                                <td className="py-2 pr-4 text-foreground whitespace-nowrap">
                                  {row.group}
                                </td>
                                <td className="py-2 px-3 text-foreground">{row.label}</td>
                                <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                                  {row.count}/{row.sample}
                                </td>
                                <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                                  {(row.share * 100).toFixed(1)}%
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              </DialogContent>
            )}
          </Dialog>
        );
      })()}
    </AppShell>
  );
}
