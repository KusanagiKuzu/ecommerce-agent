import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  Download,
  ExternalLink,
  FileText,
  History,
  Pause,
  Play,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  competitorsApi,
  type SearchProductResult,
  type WatchItem,
} from "@/api/competitors";
import { getStoredUser } from "@/api/client";
import { operationsApi } from "@/api/operations";
import { StructuredCompetitorReportView } from "@/components/competitors/StructuredCompetitorReportView";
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

const EMPTY_WATCHES: WatchItem[] = [];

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

  // Dedicated sub-pages & reports
  const [activeView, setActiveView] = React.useState<
    "list" | "group-report" | "watch-detail"
  >("list");
  const [groupReport, setGroupReport] = React.useState<string | null>(null);
  const [collectingId, setCollectingId] = React.useState<number | null>(null);
  const [historyWatch, setHistoryWatch] = React.useState<WatchItem | null>(null);
  const [watchReport, setWatchReport] = React.useState<string | null>(null);
  const [bannerMsg, setBannerMsg] = React.useState<{
    type: "ok" | "warn" | "err";
    text: string;
  } | null>(null);
  const unmountedRef = React.useRef(false);

  React.useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
    };
  }, []);

  const typeParam = productType === "__all__" ? "" : productType;

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const watchesQuery = useQuery({
    queryKey: ["competitor-watches"],
    queryFn: competitorsApi.listWatches,
    refetchInterval: ({ state }) => collectingId || state.data?.some(w => w.read_progress) ? 450 : false,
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

  const deleteWatchMutation = useMutation({
    mutationFn: (watchId: number) => competitorsApi.deleteWatch(watchId),
    onSuccess: (_, watchId) => {
      if (historyWatch?.id === watchId) {
        setHistoryWatch(null);
        setWatchReport(null);
        setActiveView("list");
      }
      setBannerMsg({ type: "ok", text: "已删除该关注商品及其历史快照" });
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
      qc.invalidateQueries({ queryKey: ["competitor-analysis"] });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "删除失败",
      }),
  });

  const handleDeleteWatch = (w: WatchItem) => {
    if (!window.confirm(`确定删除关注商品「${w.name}」吗？其历史快照也会一并移除。`)) {
      return;
    }
    deleteWatchMutation.mutate(w.id);
  };

  const groupReportMutation = useMutation({
    mutationFn: () => competitorsApi.generateGroupReport(Number(days), typeParam),
    onSuccess: (res) => {
      setGroupReport(res.report);
      setActiveView("group-report");
      setBannerMsg({ type: "ok", text: "分组变动分析报告已生成，已进入独立报告页" });
    },
    onError: (err) =>
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "生成分析报告失败",
      }),
  });

  const currentWatch = watchesQuery.data?.find(w => w.id === historyWatch?.id) ?? historyWatch;
  const reviewMutation = useMutation({
    mutationFn: ({ watch, outcome }: { watch: WatchItem; outcome?: string }) =>
      outcome && watch.review_id
        ? competitorsApi.closeReview(watch.id, watch.review_id, outcome)
        : competitorsApi.takeOver(watch.id),
    onSuccess: (watch) => {
      setHistoryWatch(old => old?.id === watch.id ? watch : old);
      qc.setQueryData<WatchItem[]>(["competitor-watches"], rows =>
        rows?.map(row => row.id === watch.id ? watch : row));
      setBannerMsg({ type: "ok", text: watch.review_id
        ? "已接管，自动采集已暂停。" : "已归档，仍暂停采集。没有提交新查询。" });
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
    },
    onError: (err) => setBannerMsg({ type: "err", text: err.message }),
  });

  const collectWatchMutation = useMutation({
    mutationFn: async (watchId: number) => {
      setBannerMsg(null);
      setCollectingId(watchId);
      try {
        return await competitorsApi.collectWatch(watchId);
      } finally {
        setCollectingId(null);
      }
    },
    onSuccess: (res, watchId) => {
      if (res.status === "pending") {
        setBannerMsg({
          type: "warn",
          text: res.detail || "数据源仍在采集中，暂未生成新快照，请稍等几秒后重试",
        });
        qc.invalidateQueries({ queryKey: ["competitor-watches"] });
        return;
      }
      if (
        res.ok === false ||
        res.status === "failed" ||
        res.status === "error" ||
        !res.snapshot_id
      ) {
        setBannerMsg({
          type: "err",
          text: res.detail || "本次商品快照采集失败，未获取到可保存的商品数据",
        });
        qc.invalidateQueries({ queryKey: ["competitor-watches"] });
        return;
      }
      setBannerMsg({
        type: "ok",
        text: res.detail || "已完成本次商品快照采集",
      });
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
      qc.invalidateQueries({ queryKey: ["competitor-analysis"] });
      qc.invalidateQueries({ queryKey: ["competitor-history", watchId] });
    },
    onError: (err) => {
      setBannerMsg({
        type: "err",
        text: err instanceof Error ? err.message : "立即采集失败",
      });
      qc.invalidateQueries({ queryKey: ["competitor-watches"] });
    },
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
          if (unmountedRef.current) return;
          const polled = await competitorsApi.pollProductSearch(res.search_id);
          if (unmountedRef.current) return;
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

  const watches = watchesQuery.data ?? EMPTY_WATCHES;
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
  const totalTracked = totals?.tracked ?? totals?.watches ?? watches.length;
  const totalPriceChanges = totals?.fields?.price ?? totals?.price_changes ?? 0;
  const groups = analysisQuery.data?.groups ?? [];
  const activeCount = watches.filter((w) => w.active).length;
  const pausedCount = watches.length - activeCount;

  const downloadMarkdown = (filename: string, text: string) => {
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <AppShell
      title="市场商品动态"
      status={statusQuery.data}
      headerRight={
        <>
          <Select value={productType} onValueChange={setProductType}>
            <SelectTrigger
              className="h-9 w-[154px] border-border-subtle bg-surface-subtle/60 text-xs font-medium"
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
              className="h-9 w-[138px] border-border-subtle bg-surface-subtle/60 text-xs font-medium"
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
              : bannerMsg.type === "warn"
                ? "border-warning-border bg-warning-soft text-warning"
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

      {/* Dedicated Full-Width Sub-Page 1: Group Competitor Analysis Report */}
      {activeView === "group-report" ? (
        <section className="space-y-6">
          <header className="flex flex-wrap items-center justify-between gap-4 border-b border-border-subtle pb-4">
            <div className="flex items-center gap-3 min-w-0">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setActiveView("list")}
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回市场商品动态
              </Button>
              <div className="min-w-0">
                <h2 className="text-lg font-semibold text-foreground truncate">
                  AI 分组商品变动分析报告（最近 {days} 天）
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {typeParam ? `商品类型：${typeParam}` : "全部关注商品"} · 核心结论与分维度重点卡片
                </p>
              </div>
            </div>
            <div className="no-print flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={!totals?.compared || groupReportMutation.isPending}
                onClick={() => groupReportMutation.mutate()}
              >
                <Sparkles className="h-3.5 w-3.5" />
                {groupReportMutation.isPending ? "生成中…" : "重新生成"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={!groupReport}
                onClick={() =>
                  groupReport &&
                  downloadMarkdown(
                    `商品分组变动报告-${typeParam || "全部"}-${days}天.md`,
                    groupReport,
                  )
                }
              >
                <Download className="h-3.5 w-3.5" />
                导出 (.md)
              </Button>
              <Button variant="ghost" size="sm" onClick={() => window.print()}>
                <Printer className="h-3.5 w-3.5" />
                打印报告
              </Button>
            </div>
          </header>

          {/* Key numbers strip for instant scanning */}
          <div className="grid grid-cols-2 gap-4 rounded-xl border border-border-subtle bg-surface-subtle/35 p-4 sm:grid-cols-4">
            <div>
              <div className="text-xs text-muted-foreground">关注商品</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-foreground">
                {formatNumber(totalTracked)}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">可对比快照</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-foreground">
                {formatNumber(totals?.compared ?? 0)}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">发生变动商品</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-foreground">
                {formatNumber(totals?.changed ?? 0)}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">价格波动</div>
              <div
                className={cn(
                  "mt-1 text-xl font-semibold tabular-nums",
                  totalPriceChanges > 0 ? "text-warning" : "text-foreground",
                )}
              >
                {formatNumber(totalPriceChanges)}
              </div>
            </div>
          </div>

          <StructuredCompetitorReportView content={groupReport} />
        </section>
      ) : activeView === "watch-detail" && historyWatch ? (
        /* Dedicated Full-Width Sub-Page 2: Single Watch History & Report */
        <section className="space-y-6">
          <header className="flex flex-wrap items-center justify-between gap-4 border-b border-border-subtle pb-4">
            <div className="flex items-center gap-3 min-w-0">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setActiveView("list")}
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回市场商品动态
              </Button>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-semibold text-foreground truncate">
                    {historyWatch.name}
                  </h2>
                  <a
                    href={historyWatch.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-muted-foreground hover:text-foreground"
                    title="打开原商品链接"
                  >
                    <ExternalLink className="h-4 w-4" />
                  </a>
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                  {historyWatch.product_type} ·{" "}
                  {PLATFORM_LABELS[historyWatch.platform] || historyWatch.platform} ·{" "}
                  商品 ID：{historyWatch.product_id}
                </p>
              </div>
            </div>
            <div className="no-print flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={!!currentWatch?.review_id || collectingId === historyWatch.id}
                onClick={() => collectWatchMutation.mutate(historyWatch.id)}
              >
                <RefreshCw
                  className={cn(
                    "h-3.5 w-3.5",
                    collectingId === historyWatch.id && "animate-spin",
                  )}
                />
                {collectingId === historyWatch.id ? "采集中…" : "立即采集"}
              </Button>
              <Button
                size="sm"
                disabled={
                  !historyQuery.data?.history?.length ||
                  watchReportMutation.isPending
                }
                onClick={() => watchReportMutation.mutate(historyWatch.id)}
              >
                <Sparkles className="h-3.5 w-3.5" />
                {watchReportMutation.isPending ? "分析中…" : "生成单品变动报告"}
              </Button>
              {watchReport && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    downloadMarkdown(
                      `单品变动报告-${historyWatch.name}.md`,
                      watchReport,
                    )
                  }
                >
                  <Download className="h-3.5 w-3.5" />
                  导出 (.md)
                </Button>
              )}
              <Button
                variant="ghost"
                size="sm"
                className="text-danger hover:bg-danger-soft hover:text-danger"
                disabled={deleteWatchMutation.isPending}
                onClick={() => handleDeleteWatch(historyWatch)}
              >
                <Trash2 className="h-3.5 w-3.5" />
                删除
              </Button>
            </div>
          </header>

          {currentWatch?.read_progress && <p role="status" className="text-sm text-warning">{currentWatch.read_progress}</p>}
          {!currentWatch?.read_progress && currentWatch?.last_error && (
            <section className="space-y-2 rounded-xl border border-border-subtle bg-surface p-4 text-sm">
              <h3 className="font-semibold">{currentWatch.review_id ? "人工接管中" : "采集异常"}</h3>
              <p className="break-words">{currentWatch.last_error}</p>
              <p>接管后暂停采集。请在供应商后台核实任务和账单，结果不明时保留接管。归档不会重新查询。</p>
              {(statusQuery.data?.user ?? getStoredUser())?.role === "admin" && (
                currentWatch.review_id ? <div className="flex flex-wrap gap-2">
                  {["未执行", "已结束并核对账单"].map(outcome => (
                    <Button key={outcome} variant="outline" disabled={reviewMutation.isPending}
                      onClick={() => {
                        if (window.confirm(`确认已核实「${currentWatch.name}」原任务${outcome}？归档后仍暂停采集。`))
                          reviewMutation.mutate({ watch: currentWatch, outcome });
                      }}>确认{outcome}并归档</Button>
                  ))}
                </div> : <Button disabled={reviewMutation.isPending}
                  onClick={() => reviewMutation.mutate({ watch: currentWatch })}>接管并暂停采集</Button>
              )}
            </section>
          )}

          {watchReport && (
            <div className="space-y-2">
              <h3 className="text-base font-semibold text-foreground">
                AI 单品变动分析报告
              </h3>
              <StructuredCompetitorReportView content={watchReport} />
            </div>
          )}

          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-foreground">
                采集快照历史（共 {historyQuery.data?.history?.length ?? 0} 条）
              </h3>
            </div>
            <div className="overflow-x-auto rounded-xl border border-border-subtle bg-surface">
              {historyQuery.isLoading ? (
                <div className="py-12 text-center text-xs text-muted-foreground">
                  正在加载快照历史…
                </div>
              ) : !historyQuery.data?.history?.length ? (
                <div className="py-12 text-center text-xs text-muted-foreground">
                  {currentWatch?.last_error ? "暂无可核实快照，请先核对采集异常。" : "暂无历史快照。"}
                </div>
              ) : (
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-border bg-surface-subtle/50 text-xs font-medium text-muted-foreground whitespace-nowrap">
                      <th className="py-2.5 px-4 text-left font-medium">采集时间</th>
                      <th className="py-2.5 px-4 text-left font-medium">商品标题 / 主图</th>
                      <th className="py-2.5 px-4 text-right font-medium">价格</th>
                      <th className="py-2.5 px-4 text-left font-medium">店铺</th>
                      <th className="py-2.5 px-4 text-left font-medium">促销 / 款式库存 / 卖点属性</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {historyQuery.data.history.map((snap, i) => {
                      const fields =
                        snap.fields && typeof snap.fields === "object"
                          ? (snap.fields as Record<string, unknown>)
                          : {};
                      const title = String(snap.title ?? fields.title ?? "快照记录");
                      const price = snap.price ?? fields.price;
                      const mainImage =
                        typeof fields.main_image === "string" && fields.main_image.trim()
                          ? fields.main_image.trim()
                          : "";
                      const shopName = fields.shop_name ? String(fields.shop_name) : "";
                      const promotion = snap.promo ?? fields.promotion ?? fields.promo;
                      const sellingPoints = fields.selling_points
                        ? String(fields.selling_points)
                        : "";
                      const salesText = fields.sales ? String(fields.sales) : "";
                      const goodRatio = fields.good_ratio ? `好评 ${String(fields.good_ratio)}` : "";
                      const skuSummary = fields.sku_summary ? String(fields.sku_summary) : "";
                      const stockText =
                        fields.stock != null && String(fields.stock).trim() !== ""
                          ? `库存 ${formatNumber(Number(fields.stock))} 件`
                          : "";
                      const deliveryFrom = fields.delivery_from
                        ? `发货：${String(fields.delivery_from)}`
                        : "";
                      const metricBadges = [
                        salesText || null,
                        goodRatio || null,
                        skuSummary || null,
                        stockText || null,
                        deliveryFrom || null,
                      ].filter(Boolean) as string[];
                      return (
                        <tr key={i} className="align-top hover:bg-surface-hover/50">
                          <td className="py-3 px-4 whitespace-nowrap tabular-nums text-xs text-muted-foreground">
                            {new Date(snap.captured_at).toLocaleString("zh-CN")}
                          </td>
                          <td className="py-3 px-4">
                            <div className="flex items-start gap-2.5">
                              {mainImage && (
                                <img
                                  src={mainImage}
                                  alt={title}
                                  className="h-10 w-10 shrink-0 rounded-md border border-border-subtle object-cover"
                                  referrerPolicy="no-referrer"
                                />
                              )}
                              <span className="font-medium text-foreground leading-snug">
                                {title}
                              </span>
                            </div>
                          </td>
                          <td className="py-3 px-4 text-right whitespace-nowrap font-semibold tabular-nums text-foreground">
                            {price != null && price !== "" ? `¥${price}` : "—"}
                          </td>
                          <td className="py-3 px-4 whitespace-nowrap text-xs text-foreground-secondary">
                            {shopName || "—"}
                          </td>
                          <td className="py-3 px-4 text-xs text-foreground-secondary max-w-[460px] leading-relaxed space-y-1.5">
                            {(promotion || metricBadges.length > 0) && (
                              <div className="flex flex-wrap items-center gap-1.5">
                                {Boolean(promotion) && (
                                  <span className="inline-flex items-center rounded-md border border-warning-border bg-warning-soft px-2 py-0.5 text-[11px] font-medium text-warning">
                                    促销：{String(promotion)}
                                  </span>
                                )}
                                {metricBadges.map((tag, ti) => (
                                  <span
                                    key={ti}
                                    className="inline-flex items-center rounded-md border border-border-subtle bg-surface-subtle/70 px-2 py-0.5 text-[11px] tabular-nums text-foreground-secondary"
                                  >
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            )}
                            {sellingPoints ? (
                              <div className="text-foreground-secondary">{sellingPoints}</div>
                            ) : !promotion && metricBadges.length === 0 ? (
                              <span>—</span>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </section>
      ) : (
        <>
          {/* Mercury/Square open borderless 4-column summary strip */}
      <section className="grid grid-cols-2 gap-y-4 border-b border-border-subtle pb-6 sm:grid-cols-4 sm:divide-x sm:divide-border-subtle">
        <div className="sm:pr-6">
          <div className="text-xs text-muted-foreground">关注商品</div>
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(totalTracked)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground tabular-nums">
            监控中 {activeCount} · 已暂停 {pausedCount}
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">可对比快照</div>
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(totals?.compared ?? 0)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            最近 {days} 天已采集
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">发生变动商品</div>
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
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
              "mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none",
              totalPriceChanges > 0 ? "text-warning" : "text-foreground",
            )}
          >
            {formatNumber(totalPriceChanges)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            近 {days} 天改价商品数
          </div>
        </div>
      </section>

      {/* Compact entry bar for generated Group AI Report (opens dedicated full-width page) */}
      {groupReport && (
        <section className="mt-6">
          <button
            type="button"
            onClick={() => setActiveView("group-report")}
            className="flex w-full items-center justify-between gap-3 rounded-xl border border-border bg-surface-subtle/40 px-4 py-3 text-left transition-colors hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
          >
            <div className="flex items-center gap-3 min-w-0">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-foreground/8 text-foreground">
                <FileText className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <div className="text-sm font-semibold text-foreground">
                  AI 分组商品变动分析报告（最近 {days} 天）
                </div>
                <div className="mt-0.5 truncate text-xs text-muted-foreground">
                  点击进入独立整页，查看核心结论横幅与分维度重点卡片
                </div>
              </div>
            </div>
            <span className="shrink-0 text-xs font-medium text-foreground">进入报告页 →</span>
          </button>
        </section>
      )}

      {/* Group breakdown table (if groups exist) */}
      {groups.length > 0 && (
        <section className="mt-7 border-b border-border-subtle pb-7">
          <h2 className="mb-3 text-sm font-semibold text-foreground">
            按商品类型汇总变动
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-border text-xs font-medium text-muted-foreground whitespace-nowrap">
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
                      {formatNumber(g.tracked ?? g.watches)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.compared)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.changed)}
                    </td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(g.fields?.price ?? g.price_changes ?? 0)}
                    </td>
                    <td className="py-2.5 pl-4 text-right tabular-nums text-foreground-secondary">
                      {formatNumber(
                        (g.fields?.promotion ?? g.promo_changes ?? 0) +
                          (g.fields?.title ?? g.title_changes ?? 0),
                      )}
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
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-medium text-muted-foreground whitespace-nowrap">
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
                    <td className="py-3 pr-4 max-w-[360px]">
                      <div className="flex items-start gap-2">
                        <span className="font-medium text-foreground line-clamp-2" title={w.name}>
                          {w.name}
                        </span>
                        <a
                          href={w.url}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-0.5 shrink-0 text-muted-foreground hover:text-foreground"
                          title="打开商品链接"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      </div>
                      <div className="mt-0.5 font-mono text-xs text-muted-foreground">
                        {w.product_id}
                      </div>
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap text-foreground-secondary">
                      {w.product_type}
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap text-foreground-secondary">
                      {PLATFORM_LABELS[w.platform] || w.platform}
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-xs">
                        <i
                          className={cn(
                            "h-1.5 w-1.5 shrink-0 rounded-full",
                            w.active ? "bg-success" : "bg-muted-foreground",
                          )}
                        />
                        <span className={w.active ? "text-foreground" : "text-muted-foreground"}>
                          {w.review_id ? "人工接管中" : w.active ? "监控中" : "已暂停"}
                        </span>
                      </span>
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap text-xs">
                      {w.read_progress ? <span role="status" className="inline-block max-w-64 whitespace-normal text-warning">{w.read_progress}</span> : w.last_error ? (
                        <span className="inline-flex items-center gap-1 text-warning">
                          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                          <span className="max-w-[240px] truncate" title={w.last_error}>
                            {w.last_error}
                          </span>
                        </span>
                      ) : (
                        <span className="whitespace-nowrap text-muted-foreground">正常</span>
                      )}
                    </td>
                    <td className="py-3 pl-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={!!w.review_id || collectingId === w.id}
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
                            setActiveView("watch-detail");
                          }}
                        >
                          <History className="h-3.5 w-3.5" />
                          详情与报告
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={!!w.review_id}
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
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-danger hover:bg-danger-soft hover:text-danger"
                          disabled={deleteWatchMutation.isPending}
                          onClick={() => handleDeleteWatch(w)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          删除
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
        </>
      )}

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
                  <SelectTrigger className="h-9 w-[126px] text-xs">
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
    </AppShell>
  );
}
