import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import {
  type ColumnDef,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  type SortingState,
  useReactTable,
} from "@tanstack/react-table";
import {
  AlertCircle,
  ArrowRight,
  ArrowUpDown,
  Calendar,
  Download,
  FileText,
  MoreHorizontal,
  Plus,
  Printer,
  RotateCcw,
  Sparkles,
  Upload,
} from "lucide-react";
import {
  type AlertItem,
  type DailyMetricRow,
  type FinanceSummary,
  operationsApi,
} from "@/api/operations";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import {
  type ChartFocusSeries,
  FinanceTrendChart,
} from "@/components/finance/FinanceTrendChart";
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
import {
  cn,
  formatCompactMoney,
  formatMoney,
  formatNumber,
  formatPct,
  formatRoi,
} from "@/lib/utils";

const PLATFORMS = [
  { value: "__all__", label: "全部平台" },
  { value: "tmall", label: "天猫" },
  { value: "taobao", label: "淘宝" },
  { value: "jd", label: "京东" },
  { value: "pdd", label: "拼多多" },
  { value: "douyin", label: "抖音" },
];

const SERIES_TABS: { key: ChartFocusSeries; label: string; dot?: string }[] = [
  { key: "all", label: "全部" },
  { key: "sales", label: "销售额", dot: "bg-indigo-500" },
  { key: "gross", label: "毛利", dot: "bg-emerald-600" },
  { key: "net", label: "净利", dot: "bg-violet-500" },
  { key: "ad", label: "广告费", dot: "bg-amber-500" },
];

const ALERT_STATUS_OPTIONS: { value: AlertItem["status"]; label: string }[] = [
  { value: "pending", label: "待处理" },
  { value: "processing", label: "处理中" },
  { value: "done", label: "已完成" },
  { value: "reviewed", label: "已复核" },
  { value: "ignored", label: "已忽略" },
];

function missingLabel(summary: FinanceSummary | undefined, deps: string[]) {
  if (!summary || !summary.row_count) return "未录入";
  const missing = summary.missing_fields || [];
  return deps.some((d) => missing.includes(d)) ? "字段缺失" : "未录入";
}

export function OverviewPage() {
  const qc = useQueryClient();
  const [platform, setPlatform] = React.useState("__all__");
  const [selectedDay, setSelectedDay] = React.useState<string>("");
  const [focusSeries, setFocusSeries] = React.useState<ChartFocusSeries>("all");
  const [activePointIdx, setActivePointIdx] = React.useState<number | null>(null);
  const [importOpen, setImportOpen] = React.useState(false);
  const [importFile, setImportFile] = React.useState<File | null>(null);
  const [alertsDialogOpen, setAlertsDialogOpen] = React.useState(false);
  const [diagnosisDialogOpen, setDiagnosisDialogOpen] = React.useState(false);
  const [statusMsg, setStatusMsg] = React.useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);
  const [sorting, setSorting] = React.useState<SortingState>([]);

  const platformParam = platform === "__all__" ? "" : platform;

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const datesQuery = useQuery({
    queryKey: ["report-dates"],
    queryFn: operationsApi.getReportDates,
  });

  React.useEffect(() => {
    const dates = datesQuery.data;
    if (dates?.length && !selectedDay) {
      setSelectedDay(dates[0]);
    }
  }, [datesQuery.data, selectedDay]);

  const financeQuery = useQuery({
    queryKey: ["finance-overview", 30, platformParam],
    queryFn: () => operationsApi.getFinanceOverview(30, platformParam),
  });

  const dailyQuery = useQuery({
    queryKey: ["daily-report", selectedDay],
    queryFn: () => operationsApi.getDailyReport(selectedDay),
    enabled: Boolean(selectedDay),
    retry: false,
  });

  const alertsQuery = useQuery({
    queryKey: ["daily-alerts", selectedDay],
    queryFn: () => operationsApi.getAlerts(selectedDay),
    enabled: Boolean(selectedDay),
  });

  const runDailyMutation = useMutation({
    mutationFn: () => operationsApi.runDailyJob(selectedDay),
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: `已生成 ${selectedDay} 运营日报` });
      qc.invalidateQueries({ queryKey: ["daily-report", selectedDay] });
      qc.invalidateQueries({ queryKey: ["daily-alerts", selectedDay] });
      qc.invalidateQueries({ queryKey: ["finance-overview"] });
    },
    onError: (err) =>
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "生成日报失败",
      }),
  });

  const resetDailyMutation = useMutation({
    mutationFn: () => operationsApi.resetDailyJob(selectedDay),
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: `已清空 ${selectedDay} 日报结果` });
      qc.invalidateQueries({ queryKey: ["daily-report", selectedDay] });
      qc.invalidateQueries({ queryKey: ["daily-alerts", selectedDay] });
    },
    onError: (err) =>
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "清空失败",
      }),
  });

  const diagnoseMutation = useMutation({
    mutationFn: () => operationsApi.diagnoseDaily(selectedDay),
    onSuccess: () => {
      setStatusMsg({ type: "ok", text: "AI 异常排查已完成，已打开诊断报告窗口" });
      setDiagnosisDialogOpen(true);
      qc.invalidateQueries({ queryKey: ["daily-report", selectedDay] });
      qc.invalidateQueries({ queryKey: ["daily-alerts", selectedDay] });
    },
    onError: (err) =>
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "AI 排查失败",
      }),
  });

  const importMutation = useMutation({
    mutationFn: (file: File) => operationsApi.importOperations(file),
    onSuccess: (res) => {
      setStatusMsg({
        type: "ok",
        text: `成功导入 ${res.rows} 条记录（涉及 ${res.days.length} 个经营日）`,
      });
      setImportOpen(false);
      setImportFile(null);
      qc.invalidateQueries({ queryKey: ["report-dates"] });
      qc.invalidateQueries({ queryKey: ["finance-overview"] });
      qc.invalidateQueries({ queryKey: ["daily-report"] });
      qc.invalidateQueries({ queryKey: ["daily-alerts"] });
    },
    onError: (err) =>
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "导入失败",
      }),
  });

  const patchAlertMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: AlertItem["status"] }) =>
      operationsApi.patchAlertStatus(id, status),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["daily-alerts", selectedDay] });
      qc.invalidateQueries({ queryKey: ["daily-report", selectedDay] });
    },
  });

  const summary = financeQuery.data?.summary;
  const dailyPoints = financeQuery.data?.daily ?? [];
  const report = dailyQuery.data;
  const alerts = alertsQuery.data ?? report?.alerts ?? [];
  const stockAlertCount = alerts.filter(
    (a) => (a.code || a.alert_type) === "stock",
  ).length;

  const activePoint =
    dailyPoints[activePointIdx ?? dailyPoints.length - 1] ?? null;

  const salesText = formatMoney(summary?.sales);
  const refundText = formatMoney(summary?.refund_amount);
  const grossText = formatMoney(summary?.gross_profit);
  const netText = formatMoney(summary?.net_profit);
  const adSpendText = formatMoney(summary?.ad_spend);
  const adRoiText = formatRoi(summary?.ad_roi);
  const breakevenText = formatRoi(summary?.breakeven_roi);

  const grossMissing = missingLabel(summary, ["sales", "refund_amount", "product_cost"]);
  const netMissing = missingLabel(summary, [
    "sales",
    "refund_amount",
    "product_cost",
    "ad_spend",
    "platform_fee",
    "logistics_fee",
  ]);
  const adZero = summary?.ad_spend != null && Number(summary.ad_spend) === 0;
  const adRoiMissing = adZero
    ? "推广费为 0"
    : missingLabel(summary, ["sales", "ad_spend"]);
  const negGross = summary?.gross_margin != null && Number(summary.gross_margin) <= 0;
  const breakevenMissing = negGross
    ? "毛利率 ≤ 0"
    : missingLabel(summary, ["sales", "refund_amount", "product_cost"]);

  const roiStatusText =
    summary?.ad_roi_status === "loss_making"
      ? "亏本投放预警"
      : summary?.ad_roi_status === "healthy"
        ? "投放健康"
        : "数据不足";

  const columns = React.useMemo<ColumnDef<DailyMetricRow>[]>(
    () => [
      {
        accessorKey: "store",
        header: "店铺",
        cell: ({ getValue }) => (
          <span className="font-medium text-foreground">{String(getValue() ?? "—")}</span>
        ),
      },
      {
        accessorKey: "sku",
        header: "SKU",
        cell: ({ getValue }) => (
          <span className="font-mono text-xs text-foreground-secondary">
            {String(getValue() ?? "—")}
          </span>
        ),
      },
      {
        accessorKey: "units",
        header: ({ column }) => (
          <button
            type="button"
            className="inline-flex items-center gap-1 cursor-pointer hover:text-foreground"
            onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
          >
            销量 <ArrowUpDown className="h-3 w-3 opacity-60" />
          </button>
        ),
        meta: { align: "right" },
        cell: ({ getValue }) => formatNumber(getValue<number | null>()),
      },
      {
        accessorKey: "units_change",
        header: "较前日",
        meta: { align: "right" },
        cell: ({ getValue }) => formatPct(getValue<number | null>()),
      },
      {
        accessorKey: "sales",
        header: ({ column }) => (
          <button
            type="button"
            className="inline-flex items-center gap-1 cursor-pointer hover:text-foreground"
            onClick={() => column.toggleSorting(column.getIsSorted() === "asc")}
          >
            销售额 <ArrowUpDown className="h-3 w-3 opacity-60" />
          </button>
        ),
        meta: { align: "right" },
        cell: ({ getValue }) => (
          <span className="font-semibold text-foreground">
            {formatCompactMoney(getValue<number | null>())}
          </span>
        ),
      },
      {
        accessorKey: "visitors",
        header: "访客",
        meta: { align: "right" },
        cell: ({ getValue }) => formatNumber(getValue<number | null>()),
      },
      {
        accessorKey: "orders",
        header: "订单",
        meta: { align: "right" },
        cell: ({ getValue }) => formatNumber(getValue<number | null>()),
      },
      {
        accessorKey: "conversion",
        header: "转化率",
        meta: { align: "right" },
        cell: ({ getValue }) => formatPct(getValue<number | null>()),
      },
      {
        accessorKey: "refund_rate",
        header: "退款率",
        meta: { align: "right" },
        cell: ({ getValue }) => formatPct(getValue<number | null>()),
      },
      {
        accessorKey: "stock",
        header: "库存",
        meta: { align: "right" },
        cell: ({ getValue }) => formatNumber(getValue<number | null>()),
      },
      {
        accessorKey: "days_of_cover",
        header: "可售天数",
        meta: { align: "right" },
        cell: ({ getValue }) => {
          const val = getValue<number | null>();
          if (val == null) return "—";
          return (
            <span
              className={cn(
                "tabular-nums",
                val <= 7 ? "font-medium text-warning" : "text-foreground-secondary",
              )}
            >
              {val} 天
            </span>
          );
        },
      },
    ],
    [],
  );

  const table = useReactTable({
    data: report?.metrics ?? [],
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const handleExportFinance = async () => {
    try {
      await operationsApi.exportFinanceCsv(30, platformParam);
      setStatusMsg({ type: "ok", text: "财务 CSV 已导出" });
    } catch (err) {
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "导出失败",
      });
    }
  };

  const handleExportDaily = async (format: "csv" | "markdown") => {
    if (!selectedDay) return;
    try {
      await operationsApi.exportDailyReport(selectedDay, format);
      setStatusMsg({ type: "ok", text: `日报 (${format.toUpperCase()}) 已导出` });
    } catch (err) {
      setStatusMsg({
        type: "err",
        text: err instanceof Error ? err.message : "导出失败",
      });
    }
  };

  return (
    <AppShell
      title="运营总览"
      status={statusQuery.data}
      headerRight={
        <>
          <Select value={platform} onValueChange={setPlatform}>
            <SelectTrigger className="h-8 w-[112px] border-border-subtle bg-surface-subtle/60 text-xs font-medium" aria-label="平台筛选">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PLATFORMS.map((p) => (
                <SelectItem key={p.value} value={p.value}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select value={selectedDay} onValueChange={setSelectedDay}>
            <SelectTrigger className="h-8 w-[132px] border-border-subtle bg-surface-subtle/60 text-xs font-medium tabular-nums" aria-label="选择经营日期">
              <span className="inline-flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5 text-muted-foreground" />
                <SelectValue placeholder="经营日期" />
              </span>
            </SelectTrigger>
            <SelectContent>
              {(datesQuery.data ?? []).map((d) => (
                <SelectItem key={d} value={d} className="tabular-nums">
                  {d}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Button variant="outline" size="default" onClick={() => setImportOpen(true)}>
            <Plus className="h-3.5 w-3.5" />
            导入数据
          </Button>

          <Button
            size="default"
            disabled={!selectedDay || runDailyMutation.isPending}
            onClick={() => runDailyMutation.mutate()}
          >
            {runDailyMutation.isPending ? "生成中…" : "生成日报"}
          </Button>

          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <Button variant="ghost" size="icon" aria-label="更多操作">
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                align="end"
                sideOffset={6}
                className="z-50 w-44 rounded-lg border border-border bg-surface p-1 shadow-lg"
              >
                <DropdownMenu.Item
                  disabled={!report || diagnoseMutation.isPending}
                  onSelect={() => diagnoseMutation.mutate()}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-foreground-secondary outline-none hover:bg-surface-hover hover:text-foreground data-[disabled]:opacity-40"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  AI 排查异常
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  onSelect={handleExportFinance}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-foreground-secondary outline-none hover:bg-surface-hover hover:text-foreground"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出财务 CSV
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  onSelect={() => window.print()}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-foreground-secondary outline-none hover:bg-surface-hover hover:text-foreground"
                >
                  <Printer className="h-3.5 w-3.5" />
                  打印看板
                </DropdownMenu.Item>
                <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />
                <DropdownMenu.Item
                  disabled={!report || resetDailyMutation.isPending}
                  onSelect={() => resetDailyMutation.mutate()}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-danger outline-none hover:bg-danger-soft data-[disabled]:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  清空当日结果
                </DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        </>
      }
    >
      {/* Whisper-thin single-line feedback / integrity notice */}
      {statusMsg && (
        <div
          className={cn(
            "no-print mb-5 flex items-center justify-between rounded-lg border px-3.5 py-2 text-xs",
            statusMsg.type === "ok"
              ? "border-success-border bg-success-soft text-success"
              : "border-danger-border bg-danger-soft text-danger",
          )}
        >
          <span>{statusMsg.text}</span>
          <button
            type="button"
            onClick={() => setStatusMsg(null)}
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            关闭
          </button>
        </div>
      )}

      {summary?.loss_making_ad_warning && (
        <div
          role="alert"
          className="mb-5 flex items-center justify-between gap-3 rounded-lg border border-danger-border bg-danger-soft px-3.5 py-2 text-xs text-danger"
        >
          <span className="inline-flex items-center gap-2">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            <span>
              <strong>亏本投放预警：</strong>当前推广 ROI（{adRoiText}）低于保本 ROI（{breakevenText}），建议核查投放计划。
            </span>
          </span>
        </div>
      )}

      {summary?.missing_notice && (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning-border/80 bg-warning-soft/70 px-3.5 py-2 text-xs text-warning">
          <span className="inline-flex items-center gap-2 min-w-0">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              财务字段缺失（成本/推广费各缺 2/9 条），依赖利润指标已留空展示，严禁按 0 估算。
            </span>
          </span>
          <button
            type="button"
            onClick={() => setImportOpen(true)}
            className="no-print inline-flex shrink-0 items-center gap-1 font-medium text-warning underline-offset-4 hover:underline cursor-pointer"
          >
            补齐导入
            <ArrowRight className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* MERCURY-STYLE OPEN TWO-COLUMN CANVAS (No nested cards, pure typography + 1px hairline) */}
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1fr)_316px] lg:gap-10">
        {/* LEFT: Primary Financial Canvas */}
        <section className="min-w-0 space-y-6">
          {/* Headline KPI + Series Switcher */}
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-xs font-medium text-muted-foreground">
                30 天销售额
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                <span className="text-[34px] font-semibold tracking-[-0.03em] leading-none tabular-nums text-foreground">
                  {salesText ?? missingLabel(summary, ["sales"])}
                </span>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {summary?.row_count
                    ? `${formatNumber(summary.row_count)} 条记录`
                    : "暂无记录"}
                  {refundText ? ` · 退款 ${refundText} (${formatPct(summary?.refund_rate)})` : ""}
                </span>
              </div>
            </div>

            {/* Clean segmented series switcher */}
            <div className="no-print inline-flex items-center rounded-lg bg-surface-subtle p-0.5 text-xs">
              {SERIES_TABS.map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setFocusSeries(tab.key)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer",
                    focusSeries === tab.key
                      ? "bg-surface text-foreground shadow-2xs"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.dot && <i className={cn("h-1.5 w-1.5 rounded-full", tab.dot)} />}
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {/* Borderless ECharts Trend Chart */}
          <FinanceTrendChart
            daily={dailyPoints}
            focusSeries={focusSeries}
            onActiveIndexChange={setActivePointIdx}
          />

          {/* Hairline-separated 4-Column Profit & Break-even ROI Strip */}
          <div className="grid grid-cols-2 gap-y-4 border-t border-border-subtle pt-5 sm:grid-cols-4 sm:divide-x sm:divide-border-subtle">
            <div className="sm:pr-5">
              <div className="text-xs text-muted-foreground">毛利 / 毛利率</div>
              <div
                className={cn(
                  "mt-1.5 text-[18px] font-semibold tabular-nums",
                  grossText ? "text-foreground" : "text-warning text-sm",
                )}
              >
                {grossText ?? grossMissing}
              </div>
              <div className="mt-0.5 text-[11.5px] text-muted-foreground tabular-nums">
                {summary?.gross_margin != null
                  ? formatPct(summary.gross_margin)
                  : "待补齐商品成本"}
              </div>
            </div>

            <div className="sm:px-5">
              <div className="text-xs text-muted-foreground">净利 / 净利率</div>
              <div
                className={cn(
                  "mt-1.5 text-[18px] font-semibold tabular-nums",
                  summary?.net_profit != null && Number(summary.net_profit) < 0
                    ? "text-danger"
                    : netText
                      ? "text-foreground"
                      : "text-warning text-sm",
                )}
              >
                {netText ?? netMissing}
              </div>
              <div className="mt-0.5 text-[11.5px] text-muted-foreground tabular-nums">
                {summary?.net_margin != null
                  ? formatPct(summary.net_margin)
                  : "待补齐成本与推广"}
              </div>
            </div>

            <div className="sm:px-5">
              <div className="text-xs text-muted-foreground">推广费与 ROI</div>
              <div
                className={cn(
                  "mt-1.5 text-[18px] font-semibold tabular-nums",
                  summary?.loss_making_ad_warning
                    ? "text-danger"
                    : adRoiText
                      ? "text-foreground"
                      : "text-warning text-sm",
                )}
              >
                {adRoiText ?? adRoiMissing}
              </div>
              <div className="mt-0.5 text-[11.5px] text-muted-foreground tabular-nums">
                {adSpendText ? `推广费 ${adSpendText}` : "待补齐推广费"}
              </div>
            </div>

            <div className="sm:pl-5">
              <div className="text-xs text-muted-foreground">保本 ROI</div>
              <div
                className={cn(
                  "mt-1.5 text-[18px] font-semibold tabular-nums",
                  summary?.ad_roi_status === "loss_making"
                    ? "text-danger"
                    : summary?.ad_roi_status === "healthy"
                      ? "text-success"
                      : breakevenText
                        ? "text-foreground"
                        : "text-warning text-sm",
                )}
              >
                {breakevenText ?? breakevenMissing}
              </div>
              <div className="mt-0.5 text-[11.5px] text-muted-foreground">
                {roiStatusText}
              </div>
            </div>
          </div>
        </section>

        {/* RIGHT: Mercury-style Borderless Daily Ledger Rail */}
        <aside className="space-y-7 border-t border-border-subtle pt-6 lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
          {/* Block 1: Single-day Operations Summary */}
          <div>
            <div className="flex items-center justify-between">
              <h2 className="text-[13px] font-semibold text-foreground">
                当日经营摘要
              </h2>
              <span className="text-xs text-muted-foreground tabular-nums">
                {selectedDay || "—"}
              </span>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-4">
              <div>
                <div className="text-xs text-muted-foreground">当日销售额</div>
                <div className="mt-1 text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                  {formatCompactMoney(report?.summary?.sales)}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">当日销量</div>
                <div className="mt-1 text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                  {formatNumber(report?.summary?.units)}
                </div>
              </div>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-border-subtle pt-3 text-xs text-muted-foreground tabular-nums">
              <span>访客 {formatNumber(report?.summary?.visitors)}</span>
              <span>转化 {formatPct(report?.summary?.conversion)}</span>
              <span>退款 {formatPct(report?.summary?.refund_rate)}</span>
            </div>
          </div>

          {/* Block 2: Live Daily Financial Snapshot Ledger (syncs with chart hover) */}
          {activePoint && (
            <div className="border-t border-border-subtle pt-5">
              <div className="flex items-center justify-between">
                <h2 className="text-[13px] font-semibold text-foreground">
                  单日财务快照
                </h2>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {activePoint.date}
                </span>
              </div>
              <dl className="mt-3 divide-y divide-border-subtle text-xs">
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">销售额</dt>
                  <dd className="font-medium tabular-nums text-foreground">
                    {formatMoney(activePoint.sales) ?? "字段缺失"}
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">毛利</dt>
                  <dd className="font-medium tabular-nums text-emerald-600 dark:text-emerald-400">
                    {formatMoney(activePoint.gross_profit) ?? "字段缺失"}
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">净利</dt>
                  <dd className="font-medium tabular-nums text-foreground">
                    {formatMoney(activePoint.net_profit) ?? "字段缺失"}
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">广告费</dt>
                  <dd className="font-medium tabular-nums text-foreground">
                    {formatMoney(activePoint.ad_spend) ?? "字段缺失"}
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">推广 / 保本 ROI</dt>
                  <dd
                    className={cn(
                      "font-semibold tabular-nums",
                      activePoint.loss_making_ad_warning
                        ? "text-danger"
                        : "text-foreground",
                    )}
                  >
                    {formatRoi(activePoint.ad_roi) ?? "缺失"} /{" "}
                    {formatRoi(activePoint.breakeven_roi) ?? "缺失"}
                  </dd>
                </div>
              </dl>
            </div>
          )}

          {/* Block 3: Anomaly & Inventory Status */}
          <div className="border-t border-border-subtle pt-5">
            <div className="flex items-center justify-between">
              <h2 className="text-[13px] font-semibold text-foreground">
                异常与库存状态
              </h2>
              <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                <i
                  className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    alerts.length === 0 ? "bg-success" : "bg-danger",
                  )}
                />
                {alerts.length === 0 ? "正常" : `${alerts.length} 项待处理`}
              </span>
            </div>
            <dl className="mt-3 divide-y divide-border-subtle text-xs">
              <div className="flex items-center justify-between py-2">
                <dt className="text-muted-foreground">经营异常</dt>
                <dd className="font-medium tabular-nums text-foreground">
                  {formatNumber(alerts.length)} 项
                </dd>
              </div>
              <div className="flex items-center justify-between py-2">
                <dt className="text-muted-foreground">库存预警</dt>
                <dd className="font-medium tabular-nums text-foreground">
                  {formatNumber(stockAlertCount)} 项
                </dd>
              </div>
              {report?.baseline_start && (
                <div className="flex items-center justify-between py-2">
                  <dt className="text-muted-foreground">对比基准期</dt>
                  <dd className="tabular-nums text-foreground-secondary">
                    {report.baseline_start} 起七日
                  </dd>
                </div>
              )}
            </dl>
          </div>
        </aside>
      </div>

      {/* BOTTOM FULL-WIDTH: Borderless Ledger Table */}
      <section className="mt-9 border-t border-border-subtle pt-7">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-2.5">
            <h2 className="text-[14px] font-semibold text-foreground">
              商品经营明细
            </h2>
            <span className="text-xs text-muted-foreground tabular-nums">
              {selectedDay || "—"} · {report?.metrics?.length ?? 0} 条商品
            </span>
          </div>
          <div className="no-print flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="sm"
              disabled={!report}
              onClick={() => handleExportDaily("csv")}
            >
              <Download className="h-3.5 w-3.5" />
              导出 CSV
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!report}
              onClick={() => handleExportDaily("markdown")}
            >
              <FileText className="h-3.5 w-3.5" />
              导出 Markdown
            </Button>
          </div>
        </div>

        {(alerts.length > 0 || Boolean(report?.agent_analysis?.report)) && (
          <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {alerts.length > 0 && (
              <button
                type="button"
                onClick={() => setAlertsDialogOpen(true)}
                className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-subtle/40 px-4 py-3 text-left transition-colors hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-danger/10 text-danger">
                    <AlertCircle className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="text-[13px] font-semibold text-foreground">
                      异常提醒与闭环跟进（{alerts.length} 项）
                    </div>
                    <div className="mt-0.5 truncate text-xs text-muted-foreground">
                      点击打开独立窗口查看全部异常明细并更新处理状态
                    </div>
                  </div>
                </div>
                <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground" />
              </button>
            )}

            {report?.agent_analysis?.report && (
              <button
                type="button"
                onClick={() => setDiagnosisDialogOpen(true)}
                className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-subtle/40 px-4 py-3 text-left transition-colors hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-foreground/8 text-foreground">
                    <Sparkles className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="text-[13px] font-semibold text-foreground">
                      AI 异常深度诊断报告
                    </div>
                    <div className="mt-0.5 truncate text-xs text-muted-foreground">
                      {selectedDay || "当日"} · 点击打开独立窗口阅读完整诊断与建议动作
                    </div>
                  </div>
                </div>
                <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground" />
              </button>
            )}
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead>
              {table.getHeaderGroups().map((hg) => (
                <tr
                  key={hg.id}
                  className="border-b border-border text-[11.5px] font-medium text-muted-foreground"
                >
                  {hg.headers.map((header) => {
                    const align = (
                      header.column.columnDef.meta as { align?: string } | undefined
                    )?.align;
                    return (
                      <th
                        key={header.id}
                        className={cn(
                          "py-2.5 pr-4 font-medium whitespace-nowrap first:pl-0 last:pr-0",
                          align === "right" ? "text-right" : "text-left",
                        )}
                      >
                        {flexRender(
                          header.column.columnDef.header,
                          header.getContext(),
                        )}
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {table.getRowModel().rows.length === 0 ? (
                <tr>
                  <td
                    colSpan={columns.length}
                    className="py-10 text-center text-xs text-muted-foreground"
                  >
                    {dailyQuery.isLoading
                      ? "正在加载运营日报…"
                      : "当前经营日暂无明细数据，点击右上角「生成日报」或「导入数据」。"}
                  </td>
                </tr>
              ) : (
                table.getRowModel().rows.map((row) => (
                  <tr
                    key={row.id}
                    className="transition-colors hover:bg-surface-hover/50"
                  >
                    {row.getVisibleCells().map((cell) => {
                      const align = (
                        cell.column.columnDef.meta as { align?: string } | undefined
                      )?.align;
                      return (
                        <td
                          key={cell.id}
                          className={cn(
                            "py-3 pr-4 whitespace-nowrap tabular-nums text-foreground-secondary first:pl-0 last:pr-0",
                            align === "right" ? "text-right" : "text-left",
                          )}
                        >
                          {flexRender(
                            cell.column.columnDef.cell,
                            cell.getContext(),
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Alerts Follow-up Dialog */}
      <Dialog open={alertsDialogOpen} onOpenChange={setAlertsDialogOpen}>
        <DialogContent className="max-w-3xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>
              异常提醒与闭环跟进（{selectedDay || "当日"} · 共 {alerts.length} 项）
            </DialogTitle>
            <DialogDescription>
              查看当日检测到的经营与库存异常，并在右侧直接更新处理状态。
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 divide-y divide-border-subtle overflow-y-auto border-t border-border-subtle">
            {alerts.length === 0 ? (
              <div className="py-10 text-center text-xs text-muted-foreground">
                当日暂无异常提醒。
              </div>
            ) : (
              alerts.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs"
                >
                  <div className="flex items-start gap-2.5 min-w-0 flex-1">
                    <span
                      className={cn(
                        "mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full",
                        item.severity === "high" ? "bg-danger" : "bg-warning",
                      )}
                    />
                    <div className="min-w-0">
                      <div className="font-medium text-foreground">
                        {item.store} · {item.sku} · {item.label || item.code}
                      </div>
                      {item.reason && (
                        <div className="mt-0.5 text-muted-foreground leading-relaxed">
                          {item.reason}
                        </div>
                      )}
                    </div>
                  </div>
                  <Select
                    value={item.status}
                    onValueChange={(val) =>
                      patchAlertMutation.mutate({
                        id: item.id,
                        status: val as AlertItem["status"],
                      })
                    }
                  >
                    <SelectTrigger className="h-8 w-[100px] text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {ALERT_STATUS_OPTIONS.map((opt) => (
                        <SelectItem key={opt.value} value={opt.value}>
                          {opt.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              ))
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* AI Diagnosis Report Dialog */}
      <Dialog open={diagnosisDialogOpen} onOpenChange={setDiagnosisDialogOpen}>
        <DialogContent className="max-w-3xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>AI 异常深度诊断报告</DialogTitle>
            <DialogDescription>
              经营日 {selectedDay || "—"} · 基于当日经营数据与异常项自动生成
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto border-t border-border-subtle pt-4 pr-1">
            {report?.agent_analysis?.report ? (
              <MarkdownContent content={report.agent_analysis.report} />
            ) : (
              <div className="py-10 text-center text-xs text-muted-foreground">
                暂无诊断报告，请先点击「AI 排查异常」。
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* Upload Dialog */}
      <Dialog open={importOpen} onOpenChange={setImportOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>导入经营数据表</DialogTitle>
            <DialogDescription>
              支持 .csv / .xlsx 格式。可分批补齐销售、商品成本、推广费与库存明细。
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (importFile) importMutation.mutate(importFile);
            }}
            className="space-y-4"
          >
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-border-strong bg-surface-subtle/40 px-4 py-8 text-center transition-colors hover:bg-surface-hover">
              <Upload className="mb-2 h-5 w-5 text-foreground" />
              <span className="text-sm font-medium text-foreground">
                {importFile ? importFile.name : "点击选择 .csv 或 .xlsx 文件"}
              </span>
              <span className="mt-1 text-xs text-muted-foreground">
                单文件最大 10 MB，系统将自动按日更新财务指标
              </span>
              <input
                type="file"
                accept=".csv,.xlsx"
                className="hidden"
                onChange={(e) => setImportFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <div className="flex items-center justify-between pt-1">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => operationsApi.downloadTemplate()}
              >
                <Download className="h-3.5 w-3.5" />
                下载表头模板
              </Button>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setImportOpen(false)}
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  disabled={!importFile || importMutation.isPending}
                >
                  {importMutation.isPending ? "导入中…" : "确认导入"}
                </Button>
              </div>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
