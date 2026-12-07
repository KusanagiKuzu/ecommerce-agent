import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ExternalLink,
  FileText,
  History,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
} from "lucide-react";
import {
  competitorsApi,
  type SearchProductResult,
  type WatchItem,
} from "@/api/competitors";
import { operationsApi } from "@/api/operations";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn, formatNumber } from "@/lib/utils";

type StatusFilter = "all" | "active" | "paused";

const PLATFORM_LABELS: Record<string, string> = {
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  pdd: "拼多多",
};

export function CompetitorsPage() {
  const qc = useQueryClient();
  const [days, setDays] = React.useState("7");
  const [productType, setProductType] = React.useState("__all__");
  const [statusFilter, setStatusFilter] = React.useState<StatusFilter>("all");
  const [searchText, setSearchText] = React.useState("");
  const [addOpen, setAddOpen] = React.useState(false);
  const [addTab, setAddTab] = React.useState<"manual" | "search">("manual");

  // Manual watch form
  const [newType, setNewType] = React.useState("");
  const [newName, setNewName] = React.useState("");
  const [newUrl, setNewUrl] = React.useState("");

  // Product search form
  const [searchPlatform, setSearchPlatform] = React.useState("jd");
  const [searchKeyword, setSearchKeyword] = React.useState("");
  const [searchResults, setSearchResults] = React.useState<SearchProductResult[]>([]);
  const [searchBusy, setSearchBusy] = React.useState(false);
  const [searchMsg, setSearchMsg] = React.useState<string | null>(null);

  // Reports & history modal
  const [groupReport, setGroupReport] = React.useState<string | null>(null);
  const [groupReportOpen, setGroupReportOpen] = React.useState(false);
  const [collectingId, setCollectingId] = React.useState<number | null>(null);
  const [historyWatch, setHistoryWatch] = React.useState<WatchItem | null>(null);
  const [watchReport, setWatchReport] = React.useState<string | null>(null);
  const [bannerMsg, setBannerMsg] = React.useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  const typeParam = productType === "__all__" ? "" : productType;

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const watchesQuery = useQuery({
    queryKey: ["competitor-watches"],
    queryFn: competitorsApi.listWatches,
  });

  const analysisQuery = useQuery({
    queryKey: ["competitor-analysis", days, typeParam],
    queryFn: () => competitorsApi.getAnalysis(Number(days), typeParam),
  });

  const platformsQuery = useQuery({
    queryKey: ["competitor-search-platforms"],
    queryFn: competitorsApi.getSearchPlatforms,
    staleTime: 60_000,
  });

  const historyQuery = useQuery({
    queryKey: ["competitor-history", historyWatch?.id],
    queryFn: () => competitorsApi.getHistory(historyWatch!.id),
    enabled: Boolean(historyWatch),
  });

  React.useEffect(() => {
    const list = platformsQuery.data;
    if (list?.length && !list.some((p) => p.value === searchPlatform)) {
      setSearchPlatform(list[0].value);
    }
  }, [platformsQuery.data, searchPlatform]);

  const createWatchMutation = useMutation({
    mutationFn: competitorsApi.createWatch,
    onSuccess: (created) => {
      setBannerMsg({ type: "ok", text: `已添加关注商品：${created.name}` });
      setAddOpen(false);
      setNewType("");
      setNewName("");
      setNewUrl("");
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
      qc.invalidateQueries({ queryKey: ["competitor-analysis"] });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "添加关注失败",
      }),
  });

  const toggleWatchMutation = useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) =>
      competitorsApi.toggleWatch(id, active),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
      qc.invalidateQueries({ queryKey: ["competitor-analysis"] });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "更新状态失败",
      }),
  });

  const groupReportMutation = useMutation({
    mutationFn: () => competitorsApi.generateGroupReport(Number(days), typeParam),
    onSuccess: (res) => {
      setGroupReport(res.report);
      setGroupReportOpen(true);
      setBannerMsg({ type: "ok", text: "分组变动分析报告已生成，已打开独立阅读窗口" });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "生成分析报告失败",
      }),
  });

  const collectWatchMutation = useMutation({
    mutationFn: async (watchId: number) => {
      setCollectingId(watchId);
      try {
        return await competitorsApi.collectWatch(watchId);
      } finally {
        setCollectingId(null);
      }
    },
    onSuccess: (res, watchId) => {
      setBannerMsg({
        type: "ok",
        text: res.detail || "已完成本次商品快照采集",
      });
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
      qc.invalidateQueries({ queryKey: ["competitor-analysis"] });
      qc.invalidateQueries({ queryKey: ["competitor-history", watchId] });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "立即采集失败",
      }),
  });

  const watchReportMutation = useMutation({
    mutationFn: (watchId: number) => competitorsApi.generateWatchReport(watchId),
    onSuccess: (res) => setWatchReport(res.report),
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "生成单品报告失败",
      }),
  });

  const handleProductSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchKeyword.trim()) return;
    setSearchBusy(true);
    setSearchMsg(null);
    setSearchResults([]);
    try {
      const res = await competitorsApi.searchProducts({
        platform: searchPlatform,
        keyword: searchKeyword.trim(),
      });
      if (res.items) {
        setSearchResults(res.items);
        if (res.items.length === 0) setSearchMsg("未找到匹配商品，请调整关键词。");
      } else if (res.pending && res.search_id) {
        setSearchMsg("正在等待数据源返回搜索结果…");
        for (let i = 0; i < 8; i++) {
          await new Promise((r) => setTimeout(r, 1500));
          const polled = await competitorsApi.pollProductSearch(res.search_id);
          if (polled.items) {
            setSearchResults(polled.items);
            setSearchMsg(polled.items.length ? null : "未找到匹配商品。");
            break;
          }
        }
      }
    } catch (err) {
      setSearchMsg(err instanceof Error ? err.message : "商品搜索失败");
    } finally {
      setSearchBusy(false);
    }
  };

  const watches = watchesQuery.data ?? [];
  const productTypes = React.useMemo(
    () => Array.from(new Set(watches.map((w) => w.product_type).filter(Boolean))),
    [watches],
  );

  const filteredWatches = React.useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return watches.filter((w) => {
      if (typeParam && w.product_type !== typeParam) return false;
      if (statusFilter === "active" && !w.active) return false;
      if (statusFilter === "paused" && w.active) return false;
      if (q) {
        const hay = `${w.name} ${w.product_type} ${w.platform} ${w.product_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [watches, typeParam, statusFilter, searchText]);

  const totals = analysisQuery.data?.totals;
  const groups = analysisQuery.data?.groups ?? [];
  const activeCount = watches.filter((w) => w.active).length;
  const pausedCount = watches.length - activeCount;

  return (
    <AppShell
      title="市场商品动态"
      status={statusQuery.data}
      headerRight={
        <>
          <Select value={productType} onValueChange={setProductType}>
            <SelectTrigger
              className="h-8 w-[124px] border-border-subtle bg-surface-subtle/60 text-xs font-medium"
              aria-label="按商品类型筛选"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__all__">全部类型</SelectItem>
              {productTypes.map((t) => (
                <SelectItem key={t} value={t}>
                  {t}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select value={days} onValueChange={setDays}>
            <SelectTrigger
              className="h-8 w-[112px] border-border-subtle bg-surface-subtle/60 text-xs font-medium"
              aria-label="选择分析周期"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="7">最近 7 天</SelectItem>
              <SelectItem value="30">最近 30 天</SelectItem>
            </SelectContent>
          </Select>

          <Button
            variant="outline"
            disabled={!totals?.compared || groupReportMutation.isPending}
            onClick={() => groupReportMutation.mutate()}
          >
            <Sparkles className="h-3.5 w-3.5" />
            {groupReportMutation.isPending ? "生成中…" : "分组分析报告"}
          </Button>

          <Button
            onClick={() => {
              setAddTab("manual");
              setAddOpen(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" />
            添加关注商品
          </Button>
        </>
      }
    >
      {bannerMsg && (
        <div
          className={cn(
            "mb-5 flex items-center justify-between rounded-lg border px-3.5 py-2 text-xs",
            bannerMsg.type === "ok"
              ? "border-success-border bg-success-soft text-success"
              : "border-danger-border bg-danger-soft text-danger",
          )}
        >
          <span>{bannerMsg.text}</span>
          <button
            type="button"
            onClick={() => setBannerMsg(null)}
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            关闭
          </button>
        </div>
      )}

      {/* Mercury/Square open borderless 4-column summary strip */}
      <section className="grid grid-cols-2 gap-y-4 border-b border-border-subtle pb-6 sm:grid-cols-4 sm:divide-x sm:divide-border-subtle">
        <div className="sm:pr-6">
          <div className="text-xs text-muted-foreground">关注商品</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(totals?.watches ?? watches.length)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground tabular-nums">
            监控中 {activeCount} · 已暂停 {pausedCount}
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">可对比快照</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(totals?.compared ?? 0)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            最近 {days} 天已采集
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">发生变动商品</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(totals?.changed ?? 0)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            标题 / 主图 / 卖点 / 促销
          </div>
        </div>

        <div className="sm:pl-6">
          <div className="text-xs text-muted-foreground">价格波动</div>
          <div
            className={cn(
              "mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none",
              (totals?.price_changes ?? 0) > 0 ? "text-warning" : "text-foreground",
            )}
          >
            {formatNumber(totals?.price_changes ?? 0)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            {statusQuery.data?.market_source
              ? `数据源：${statusQuery.data.market_source}`
              : "自动选择已启用 MCP"}
          </div>
        </div>
      </section>

      {/* Compact entry bar for generated Group AI Report (opens in Dialog) */}
      {groupReport && (
        <section className="mt-6">
          <button
            type="button"
            onClick={() => setGroupReportOpen(true)}
            className="flex w-full items-center justify-between gap-3 rounded-xl border border-border bg-surface-subtle/40 px-4 py-3 text-left transition-colors hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
          >
            <div className="flex items-center gap-3 min-w-0">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-foreground/8 text-foreground">
                <FileText className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <div className="text-[13px] font-semibold text-foreground">
                  AI 分组商品变动分析报告（最近 {days} 天）
                </div>
                <div className="mt-0.5 truncate text-xs text-muted-foreground">
                  点击打开独立窗口阅读完整变动分析报告
                </div>
              </div>
            </div>
            <span className="shrink-0 text-xs font-medium text-foreground">查看报告</span>
          </button>
        </section>
      )}

      {/* Group breakdown table (if groups exist) */}
      {groups.length > 0 && (
        <section className="mt-7 border-b border-border-subtle pb-7">
          <h2 className="mb-3 text-[13.5px] font-semibold text-foreground">
            按商品类型汇总变动
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-border text-[11.5px] font-medium text-muted-foreground">
                  <th className="py-2 pr-4 text-left font-medium">商品类型</th>
                  <th className="py-2 px-4 text-right font-medium">关注数</th>
                  <th className="py-2 px-4 text-right font-medium">可对比</th>
                  <th className="py-2 px-4 text-right font-medium">有变动</th>
                  <th className="py-2 px-4 text-right font-medium">价格变动</th>
                  <th className="py-2 pl-4 text-right font-medium">促销/标题变动</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {groups.map((g) => (
                  <tr key={g.product_type} className="hover:bg-surface-hover/50">
                    <td className="py-2.5 pr-4 font-medium text-foreground">
                      {g.product_type}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.watches)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.compared)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.changed)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.price_changes)}
                    </td>
                    <td className="py-2.5 pl-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber((g.promo_changes ?? 0) + (g.title_changes ?? 0))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Square + Klaviyo style filter bar & borderless watch list table */}
      <section className="mt-7">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center gap-1 border-b border-transparent">
            {(
              [
                { key: "all", label: `全部 (${watches.length})` },
                { key: "active", label: `监控中 (${activeCount})` },
                { key: "paused", label: `已暂停 (${pausedCount})` },
              ] as { key: StatusFilter; label: string }[]
            ).map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setStatusFilter(tab.key)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer",
                  statusFilter === tab.key
                    ? "bg-surface-subtle text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
            <input
              type="search"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="搜索商品名称、类型或平台…"
              className="h-8 w-full rounded-lg border border-border-subtle bg-surface-subtle/50 pl-8 pr-3 text-xs text-foreground outline-none transition-colors focus:border-border-strong focus:bg-surface"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="border-b border-border text-[11.5px] font-medium text-muted-foreground">
                <th className="py-2.5 pr-4 text-left font-medium">商品名称</th>
                <th className="py-2.5 px-4 text-left font-medium">商品类型</th>
                <th className="py-2.5 px-4 text-left font-medium">平台</th>
                <th className="py-2.5 px-4 text-left font-medium">状态</th>
                <th className="py-2.5 px-4 text-left font-medium">采集诊断</th>
                <th className="py-2.5 pl-4 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {filteredWatches.length === 0 ? (
                <tr>
                  <td
                    colSpan={6}
                    className="py-14 text-center text-xs text-muted-foreground"
                  >
                    {watchesQuery.isLoading
                      ? "正在加载关注商品…"
                      : "暂无符合条件的关注商品，点击右上角「添加关注商品」开始监控竞品价格与标题变动。"}
                  </td>
                </tr>
              ) : (
                filteredWatches.map((w) => (
                  <tr
                    key={w.id}
                    className="transition-colors hover:bg-surface-hover/50"
                  >
                    <td className="py-3 pr-4">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-foreground">{w.name}</span>
                        <a
                          href={w.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-muted-foreground hover:text-foreground"
                          title="打开商品链接"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                        {w.product_id}
                      </div>
                    </td>
                    <td className="py-3 px-4 text-foreground-secondary">
                      {w.product_type}
                    </td>
                    <td className="py-3 px-4 text-foreground-secondary">
                      {PLATFORM_LABELS[w.platform] || w.platform}
                    </td>
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1.5 text-xs">
                        <i
                          className={cn(
                            "h-1.5 w-1.5 rounded-full",
                            w.active ? "bg-success" : "bg-muted-foreground",
                          )}
                        />
                        <span className={w.active ? "text-foreground" : "text-muted-foreground"}>
                          {w.active ? "监控中" : "已暂停"}
                        </span>
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs">
                      {w.last_error ? (
                        <span className="inline-flex items-center gap-1 text-warning">
                          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                          <span className="max-w-[240px] truncate" title={w.last_error}>
                            {w.last_error}
                          </span>
                        </span>
                      ) : (
                        <span className="text-muted-foreground">正常</span>
                      )}
                    </td>
                    <td className="py-3 pl-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={collectingId === w.id}
                          onClick={() => collectWatchMutation.mutate(w.id)}
                        >
                          <RefreshCw
                            className={cn(
                              "h-3.5 w-3.5",
                              collectingId === w.id && "animate-spin",
                            )}
                          />
                          {collectingId === w.id ? "采集中…" : "立即采集"}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            setWatchReport(null);
                            setHistoryWatch(w);
                          }}
                        >
                          <History className="h-3.5 w-3.5" />
                          历史
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() =>
                            toggleWatchMutation.mutate({
                              id: w.id,
                              active: !w.active,
                            })
                          }
                        >
                          {w.active ? (
                            <>
                              <Pause className="h-3.5 w-3.5" />
                              暂停
                            </>
                          ) : (
                            <>
                              <Play className="h-3.5 w-3.5" />
                              恢复
                            </>
                          )}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Add Watch Dialog (Manual URL + MCP Search) */}
      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>添加关注商品</DialogTitle>
            <DialogDescription>
              粘贴天猫、淘宝、京东或抖音商城商品链接，或通过已启用的 MCP 搜索商品并一键填充。
            </DialogDescription>
          </DialogHeader>

          <div className="mb-4 inline-flex rounded-lg bg-surface-subtle p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setAddTab("manual")}
              className={cn(
                "rounded-md px-3 py-1 font-medium cursor-pointer",
                addTab === "manual"
                  ? "bg-surface text-foreground shadow-2xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              粘贴链接添加
            </button>
            <button
              type="button"
              onClick={() => setAddTab("search")}
              className={cn(
                "rounded-md px-3 py-1 font-medium cursor-pointer",
                addTab === "search"
                  ? "bg-surface text-foreground shadow-2xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              MCP 搜索商品
            </button>
          </div>

          {addTab === "manual" ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createWatchMutation.mutate({
                  product_type: newType.trim(),
                  name: newName.trim(),
                  url: newUrl.trim(),
                });
              }}
              className="space-y-3.5"
            >
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-foreground-secondary">
                    商品类型
                  </label>
                  <input
                    required
                    maxLength={120}
                    value={newType}
                    onChange={(e) => setNewType(e.target.value)}
                    placeholder="例如：便携风扇"
                    className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-foreground-secondary">
                    商品名称
                  </label>
                  <input
                    required
                    maxLength={180}
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="方便识别的简称"
                    className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  商品链接
                </label>
                <input
                  type="url"
                  required
                  maxLength={1000}
                  value={newUrl}
                  onChange={(e) => setNewUrl(e.target.value)}
                  placeholder="https://item.jd.com/..."
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setAddOpen(false)}
                >
                  取消
                </Button>
                <Button type="submit" disabled={createWatchMutation.isPending}>
                  {createWatchMutation.isPending ? "保存中…" : "添加关注"}
                </Button>
              </div>
            </form>
          ) : (
            <div className="space-y-3.5">
              <form onSubmit={handleProductSearch} className="flex gap-2">
                <Select value={searchPlatform} onValueChange={setSearchPlatform}>
                  <SelectTrigger className="h-9 w-[104px] text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(platformsQuery.data?.length
                      ? platformsQuery.data
                      : [
                          { value: "jd", label: "京东" },
                          { value: "tmall", label: "天猫" },
                          { value: "taobao", label: "淘宝" },
                          { value: "douyin", label: "抖音" },
                        ]
                    ).map((p) => (
                      <SelectItem key={p.value} value={p.value}>
                        {p.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <input
                  required
                  value={searchKeyword}
                  onChange={(e) => setSearchKeyword(e.target.value)}
                  placeholder="输入商品名称或型号…"
                  className="h-9 flex-1 rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
                <Button type="submit" disabled={searchBusy}>
                  {searchBusy ? "搜索中…" : "搜索"}
                </Button>
              </form>

              {searchMsg && (
                <p className="text-xs text-muted-foreground">{searchMsg}</p>
              )}

              {searchResults.length > 0 && (
                <div className="max-h-60 divide-y divide-border-subtle overflow-y-auto rounded-lg border border-border">
                  {searchResults.map((item, idx) => (
                    <div
                      key={idx}
                      className="flex items-center justify-between gap-3 px-3 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-foreground">
                          {item.name || item.title || "未命名商品"}
                        </div>
                        <div className="mt-0.5 text-muted-foreground tabular-nums">
                          {item.price != null ? `¥${item.price}` : ""}
                          {item.shop ? ` · ${item.shop}` : ""}
                        </div>
                      </div>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setNewName(item.name || item.title || "");
                          setNewUrl(item.url || "");
                          if (!newType) setNewType(searchKeyword.trim());
                          setAddTab("manual");
                        }}
                      >
                        选用
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Watch History & Single Report Dialog */}
      <Dialog
        open={Boolean(historyWatch)}
        onOpenChange={(open) => {
          if (!open) {
            setHistoryWatch(null);
            setWatchReport(null);
          }
        }}
      >
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>{historyWatch?.name}</DialogTitle>
            <DialogDescription>
              {historyWatch?.product_type} ·{" "}
              {historyWatch ? PLATFORM_LABELS[historyWatch.platform] || historyWatch.platform : ""} ·{" "}
              {historyWatch?.product_id}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-muted-foreground">
                采集快照历史（共 {historyQuery.data?.history?.length ?? 0} 条）
              </span>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!historyWatch || collectingId === historyWatch.id}
                  onClick={() =>
                    historyWatch && collectWatchMutation.mutate(historyWatch.id)
                  }
                >
                  <RefreshCw
                    className={cn(
                      "h-3.5 w-3.5",
                      historyWatch && collectingId === historyWatch.id && "animate-spin",
                    )}
                  />
                  {historyWatch && collectingId === historyWatch.id ? "采集中…" : "立即采集"}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={
                    !historyQuery.data?.history?.length ||
                    watchReportMutation.isPending
                  }
                  onClick={() =>
                    historyWatch && watchReportMutation.mutate(historyWatch.id)
                  }
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {watchReportMutation.isPending ? "分析中…" : "生成单品变动报告"}
                </Button>
              </div>
            </div>

            {watchReport && (
              <div className="max-h-60 overflow-y-auto rounded-lg border border-border bg-surface-subtle/50 p-4 text-xs leading-relaxed">
                <MarkdownContent content={watchReport} />
              </div>
            )}

            <div className="max-h-64 divide-y divide-border-subtle overflow-y-auto border-t border-border-subtle">
              {historyQuery.isLoading ? (
                <div className="py-8 text-center text-xs text-muted-foreground">
                  正在加载快照历史…
                </div>
              ) : !historyQuery.data?.history?.length ? (
                <div className="py-8 text-center text-xs text-muted-foreground">
                  暂无历史快照，等待定时采集任务执行后自动记录。
                </div>
              ) : (
                historyQuery.data.history.map((snap, i) => (
                  <div
                    key={i}
                    className="flex items-center justify-between gap-3 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-foreground">
                        {snap.title || "快照记录"}
                      </div>
                      <div className="mt-0.5 text-muted-foreground tabular-nums">
                        {new Date(snap.captured_at).toLocaleString("zh-CN")}
                        {snap.promo ? ` · ${snap.promo}` : ""}
                      </div>
                    </div>
                    <div className="shrink-0 font-semibold tabular-nums text-foreground">
                      {snap.price != null ? `¥${snap.price}` : "—"}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Group AI Report Dialog */}
      <Dialog open={groupReportOpen} onOpenChange={setGroupReportOpen}>
        <DialogContent className="max-w-3xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>AI 分组商品变动分析报告（最近 {days} 天）</DialogTitle>
            <DialogDescription>
              {typeParam ? `商品类型：${typeParam}` : "全部关注商品"} · 基于周期快照自动生成
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto border-t border-border-subtle pt-4 pr-1">
            {groupReport ? (
              <MarkdownContent content={groupReport} />
            ) : (
              <div className="py-10 text-center text-xs text-muted-foreground">
                暂无分组变动报告。
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
