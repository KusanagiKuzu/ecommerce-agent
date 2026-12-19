import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
  ArrowLeft,
  ArrowRight,
  ArrowUpDown,
  ClipboardList,
  Download,
  FileText,
  Plus,
  Printer,
  RotateCcw,
  Sparkles,
  Upload,
} from "lucide-react";
import {
  type AlertItem,
  type DailyMetricRow,
  type FinanceDailyPoint,
  type FinanceSummary,
  operationsApi,
} from "@/api/operations";
import {
  type ChartFocusSeries,
  FinanceTrendChart,
} from "@/components/finance/FinanceTrendChart";
import { AppShell } from "@/components/layout/AppShell";
import { AdReportsDialog } from "@/components/operations/AdReportsDialog";
import { ALERT_TYPE_LABELS, useInvestigationPanel } from "@/components/operations/InvestigationPanel";
import { StructuredDiagnosisView } from "@/components/operations/StructuredDiagnosisView";
import { Button } from "@/components/ui/button";
import { DateCalendarPicker } from "@/components/ui/date-calendar-picker";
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

const EMPTY_DATES: string[] = [];
const EMPTY_DAILY_POINTS: FinanceDailyPoint[] = [];
const EMPTY_METRICS: DailyMetricRow[] = [];
const EMPTY_ALERTS: AlertItem[] = [];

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
  const [activeSubPage, setActiveSubPage] = React.useState<
    "overview" | "daily" | "alerts" | "diagnosis"
  >("overview");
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

  const investigation = useInvestigationPanel(!!statusQuery.data?.ad_reports_enabled);
  const investigationStores = statusQuery.data?.investigations_enabled
    ? statusQuery.data.investigation_stores ?? []
    : [];
  const canInvestigate = investigationStores.length > 0;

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
    onSuccess: (data) => {
      qc.setQueryData(["daily-report", selectedDay], data);
      qc.setQueryData(["daily-alerts", selectedDay], data.alerts ?? []);
      setStatusMsg({
        type: "ok",
        text: `已快速生成 ${selectedDay} 运营日报（共 ${data.metrics?.length ?? 0} 款商品，${data.alerts?.length ?? 0} 项异常；如需深度归因可点击「AI 排查异常」）`,
      });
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
      qc.removeQueries({ queryKey: ["daily-report", selectedDay] });
      qc.setQueryData(["daily-alerts", selectedDay], []);
      setActiveSubPage("overview");
      setStatusMsg({ type: "ok", text: `已清空 ${selectedDay} 日报与异常结果` });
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
      setStatusMsg({ type: "ok", text: "AI 异常排查已完成，已进入分类诊断报告页" });
      setActiveSubPage("diagnosis");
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
  const dailyPoints = financeQuery.data?.daily ?? EMPTY_DAILY_POINTS;
  const report = dailyQuery.isError ? undefined : dailyQuery.data;
  const alerts = alertsQuery.data ?? report?.alerts ?? EMPTY_ALERTS;
  const tableData = React.useMemo(
    () => report?.metrics ?? EMPTY_METRICS,
    [report?.metrics],
  );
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
        header: "商品",
        cell: ({ getValue }) => (
          <span className="font-medium text-foreground-secondary">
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
        id: "days_of_cover",
        accessorFn: (row) => row.days_of_cover ?? row.stock_days ?? null,
        header: "可售天数",
        meta: { align: "right" },
        cell: ({ getValue }) => {
          const val = getValue<number | null>();
          if (val == null || !Number.isFinite(Number(val))) return "—";
          const daysNum = Number(val);
          const display = Number.isInteger(daysNum) ? String(daysNum) : daysNum.toFixed(1);
          return (
            <span
              className={cn(
                "tabular-nums",
                daysNum <= 7 ? "font-medium text-warning" : "text-foreground-secondary",
              )}
            >
              {display} 天
            </span>
          );
        },
      },
    ],
    [],
  );

  const table = useReactTable({
    data: tableData,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    autoResetPageIndex: false,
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

  const handleExportDiagnosis = () => {
    const text = report?.agent_analysis?.report;
    if (!text) return;
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `AI异常诊断-${selectedDay || "当日"}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <AppShell
      title="运营总览"
      status={statusQuery.data}
      headerRight={
        <>
          <Select value={platform} onValueChange={setPlatform}>
            <SelectTrigger className="h-9 w-[138px] border-border-subtle bg-surface-subtle/60 text-xs font-medium" aria-label="平台筛选">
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

          <DateCalendarPicker
            value={selectedDay}
            onChange={setSelectedDay}
            availableDates={datesQuery.data ?? EMPTY_DATES}
          />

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

          <Button
            variant="outline"
            size="default"
            disabled={!report || diagnoseMutation.isPending}
            onClick={() => diagnoseMutation.mutate()}
          >
            <Sparkles className="h-3.5 w-3.5" />
            {diagnoseMutation.isPending ? "排查中…" : "AI 排查异常"}
          </Button>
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
              {summary.missing_notice}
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

      {/* Dedicated Full-Width Sub-Pages (keeping left sidebar visible) */}
      {activeSubPage !== "overview" ? (
        <section className="space-y-6">
          <header className="flex flex-wrap items-center justify-between gap-4 border-b border-border-subtle pb-4">
            <div className="flex items-center gap-3 min-w-0">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setActiveSubPage("overview")}
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回运营总览
              </Button>
              <div className="min-w-0">
                <h2 className="text-[16px] font-semibold text-foreground truncate">
                  {activeSubPage === "daily" &&
                    `${selectedDay || "当日"} 运营日报（商品经营明细）`}
                  {activeSubPage === "alerts" &&
                    `${selectedDay || "当日"} 异常提醒与闭环跟进`}
                  {activeSubPage === "diagnosis" &&
                    `${selectedDay || "当日"} AI 异常深度诊断报告`}
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                  {activeSubPage === "daily" &&
                    `共 ${report?.metrics?.length ?? 0} 款商品${report?.baseline_start ? ` · 对比基准期 ${report.baseline_start} 起七日` : ""}`}
                  {activeSubPage === "alerts" &&
                    `共 ${alerts.length} 项异常提醒（其中库存预警 ${stockAlertCount} 项）`}
                  {activeSubPage === "diagnosis" &&
                    `异常 ${alerts.length} 条 · 覆盖 ${report?.metrics?.length ?? 0} 款商品 · 按「原因线索 / 排查项 / 建议动作」分类呈现`}
                </p>
              </div>
            </div>

            <div className="no-print flex flex-wrap items-center gap-2">
              {activeSubPage === "daily" && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!report}
                    onClick={() => handleExportDaily("csv")}
                  >
                    <Download className="h-3.5 w-3.5" />
                    导出 CSV
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!report}
                    onClick={() => handleExportDaily("markdown")}
                  >
                    <FileText className="h-3.5 w-3.5" />
                    导出 Markdown
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-danger hover:bg-danger-soft hover:text-danger"
                    disabled={!report || resetDailyMutation.isPending}
                    onClick={() => resetDailyMutation.mutate()}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    {resetDailyMutation.isPending ? "清空中…" : "清空当日结果"}
                  </Button>
                </>
              )}

              {activeSubPage === "alerts" && canInvestigate && investigation.archive}
              {activeSubPage === "alerts" && (
                <Button
                  size="sm"
                  disabled={!report || diagnoseMutation.isPending}
                  onClick={() => diagnoseMutation.mutate()}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {diagnoseMutation.isPending ? "排查中…" : "AI 排查异常"}
                </Button>
              )}

              {activeSubPage === "diagnosis" && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!report || diagnoseMutation.isPending}
                    onClick={() => diagnoseMutation.mutate()}
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {diagnoseMutation.isPending ? "排查中…" : "重新 AI 排查"}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!report?.agent_analysis?.report}
                    onClick={handleExportDiagnosis}
                  >
                    <Download className="h-3.5 w-3.5" />
                    导出诊断 (.md)
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => window.print()}>
                    <Printer className="h-3.5 w-3.5" />
                    打印报告
                  </Button>
                </>
              )}
            </div>
          </header>

          {/* Sub-page 1: Full-width Daily Operations Table */}
          {activeSubPage === "daily" && (
            <div className="space-y-5">
              <div className="grid grid-cols-2 gap-4 rounded-xl border border-border-subtle bg-surface-subtle/35 p-4 sm:grid-cols-5">
                <div>
                  <div className="text-xs text-muted-foreground">当日销售额</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                    {formatCompactMoney(report?.summary?.sales)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">当日销量</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                    {formatNumber(report?.summary?.units)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">总访客</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                    {formatNumber(report?.summary?.visitors)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">平均转化率</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                    {formatPct(report?.summary?.conversion)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">平均退款率</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                    {formatPct(report?.summary?.refund_rate)}
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    {table.getHeaderGroups().map((hg) => (
                      <tr
                        key={hg.id}
                        className="border-b border-border text-xs font-medium text-muted-foreground"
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
                          className="py-12 text-center text-xs text-muted-foreground"
                        >
                          {dailyQuery.isLoading
                            ? "正在加载运营日报…"
                            : "当前经营日暂无明细数据，请先点击右上角「生成日报」或「导入数据」。"}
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
            </div>
          )}

          {/* Sub-page 2: Full-width Alerts & Follow-up */}
          {activeSubPage === "alerts" && (
            <div className="divide-y divide-border-subtle rounded-xl border border-border-subtle bg-surface">
              {alerts.length === 0 ? (
                <div className="py-14 text-center text-xs text-muted-foreground">
                  当日暂无经营或库存异常提醒。
                </div>
              ) : (
                alerts.map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-4 px-5 py-4 text-sm"
                  >
                    <div className="flex items-start gap-3 min-w-0 basis-full sm:flex-1 [overflow-wrap:anywhere]">
                      <span
                        className={cn(
                          "mt-1.5 h-2 w-2 shrink-0 rounded-full",
                          item.severity === "high" ? "bg-danger" : "bg-warning",
                        )}
                      />
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2 font-medium text-foreground">
                          <span>{item.store}</span>
                          <span className="text-muted-foreground">·</span>
                          <span>{item.sku}</span>
                          <span
                            className={cn(
                              "rounded-full px-2 py-0.5 text-xs font-medium",
                              item.severity === "high"
                                ? "bg-danger-soft text-danger"
                                : "bg-warning-soft text-warning",
                            )}
                          >
                            {item.label ||
                              ALERT_TYPE_LABELS[item.code || item.alert_type || ""] ||
                              item.code ||
                              "经营异常"}
                          </span>
                        </div>
                        {item.reason && (
                          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                            {item.reason}
                          </p>
                        )}
                      </div>
                    </div>

                    {investigationStores.includes(item.store) && (
                      <div className="flex flex-wrap items-center gap-2">
                        {investigation.error && investigation.create.variables?.item.id === item.id && (
                          <span role="alert" className="text-xs text-danger">{investigation.error}</span>
                        )}
                        <Button size="sm" variant="outline"
                          disabled={!item.id || !selectedDay || investigation.create.isPending}
                          onClick={() => investigation.create.mutate({ item, date: selectedDay })}>
                          发起或查看调查
                        </Button>
                      </div>
                    )}
                    <Select
                      value={item.status}
                      onValueChange={(val) =>
                        patchAlertMutation.mutate({
                          id: item.id,
                          status: val as AlertItem["status"],
                        })
                      }
                    >
                      <SelectTrigger className="h-9 w-[128px] text-xs">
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
          )}

          {/* Sub-page 3: Full-width Structured AI Diagnosis Report */}
          {activeSubPage === "diagnosis" && (
            <StructuredDiagnosisView content={report?.agent_analysis?.report} />
          )}
        </section>
      ) : (
        <>
          {/* MERCURY-STYLE OPEN TWO-COLUMN CANVAS (No nested cards, pure typography + 1px hairline) */}
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1fr)_372px] lg:gap-10">
        {/* LEFT: Primary Financial Canvas */}
        <section className="min-w-0 space-y-6">
          {/* Headline KPI + Series Switcher */}
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-xs font-medium text-muted-foreground">
                30 天销售额
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                <span className="text-[38px] font-semibold tracking-[-0.03em] leading-none tabular-nums text-foreground">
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

            {/* Clean segmented series switcher + finance export & print actions */}
            <div className="no-print flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center rounded-lg bg-surface-subtle p-0.5 text-xs">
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
              <Button variant="ghost" size="sm" onClick={handleExportFinance}>
                <Download className="h-3.5 w-3.5" />
                导出财务 CSV
              </Button>
              <Button variant="ghost" size="sm" onClick={() => window.print()}>
                <Printer className="h-3.5 w-3.5" />
                打印看板
              </Button>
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
              <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">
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
              <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">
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
              <div className="mt-0.5 text-xs text-muted-foreground tabular-nums">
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
              <div className="mt-0.5 text-xs text-muted-foreground">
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
              <h2 className="text-sm font-semibold text-foreground">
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
                <h2 className="text-sm font-semibold text-foreground">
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
              <h2 className="text-sm font-semibold text-foreground">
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

      {/* BOTTOM FULL-WIDTH: 3 Clickable Report Entry Cards (open dedicated full-width pages) */}
      <section className="mt-9 border-t border-border-subtle pt-7">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-2.5">
            <h2 className="text-[15.5px] font-semibold text-foreground">
              运营日报与报告列表
            </h2>
            <span className="text-xs text-muted-foreground tabular-nums">
              {selectedDay || "—"} · 点击任一报告进入独立页面查看
            </span>
          </div>
          <div className="no-print flex flex-wrap items-center gap-1.5">
            {canInvestigate && statusQuery.data?.ad_reports_enabled && (
              <AdReportsDialog stores={investigationStores} />
            )}
            {canInvestigate && investigation.archive}
            <Button
              variant="ghost"
              size="sm"
              className="text-danger hover:bg-danger-soft hover:text-danger"
              disabled={!report || resetDailyMutation.isPending}
              onClick={() => resetDailyMutation.mutate()}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {resetDailyMutation.isPending ? "清空中…" : "清空当日结果"}
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
          {/* Entry 1: Daily Operations Report */}
          <button
            type="button"
            onClick={() => setActiveSubPage("daily")}
            className="group flex flex-col justify-between gap-4 rounded-xl border border-border bg-surface-subtle/35 p-4 text-left transition-all hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
          >
            <div className="flex items-start justify-between gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-foreground/8 text-foreground">
                <ClipboardList className="h-4 w-4" />
              </span>
              <span className="rounded-full bg-surface px-2.5 py-0.5 text-xs font-medium tabular-nums text-foreground-secondary border border-border-subtle">
                {report?.metrics?.length ?? 0} 款商品
              </span>
            </div>
            <div>
              <div className="text-sm font-semibold text-foreground">
                运营日报（商品经营明细）
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                {selectedDay || "当日"} · 查看各店铺与商品的销量、销售额、转化、退款及库存明细并支持导出
              </p>
            </div>
            <div className="flex items-center justify-between border-t border-border-subtle pt-2.5 text-xs font-medium text-foreground">
              <span>点击查看明细页</span>
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-foreground" />
            </div>
          </button>

          {/* Entry 2: Alerts & Follow-up */}
          <button
            type="button"
            onClick={() => setActiveSubPage("alerts")}
            className="group flex flex-col justify-between gap-4 rounded-xl border border-border bg-surface-subtle/35 p-4 text-left transition-all hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
          >
            <div className="flex items-start justify-between gap-3">
              <span
                className={cn(
                  "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg",
                  alerts.length > 0
                    ? "bg-danger/10 text-danger"
                    : "bg-success/10 text-success",
                )}
              >
                <AlertCircle className="h-4 w-4" />
              </span>
              <span
                className={cn(
                  "rounded-full px-2.5 py-0.5 text-xs font-medium tabular-nums border",
                  alerts.length > 0
                    ? "bg-danger-soft text-danger border-danger-border"
                    : "bg-success-soft text-success border-success-border",
                )}
              >
                {alerts.length > 0 ? `${alerts.length} 项异常` : "经营正常"}
              </span>
            </div>
            <div>
              <div className="text-sm font-semibold text-foreground">
                异常提醒与闭环跟进
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                {selectedDay || "当日"} · 集中核查销量波动、高退款、库存预警并逐条更新处理进度
              </p>
            </div>
            <div className="flex items-center justify-between border-t border-border-subtle pt-2.5 text-xs font-medium text-foreground">
              <span>点击查看异常页</span>
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-foreground" />
            </div>
          </button>

          {/* Entry 3: AI Deep Diagnosis Report */}
          <button
            type="button"
            onClick={() => setActiveSubPage("diagnosis")}
            className="group flex flex-col justify-between gap-4 rounded-xl border border-border bg-surface-subtle/35 p-4 text-left transition-all hover:border-border-strong hover:bg-surface-hover/60 cursor-pointer"
          >
            <div className="flex items-start justify-between gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-500/10 text-indigo-600 dark:text-indigo-400">
                <Sparkles className="h-4 w-4" />
              </span>
              <span
                className={cn(
                  "rounded-full px-2.5 py-0.5 text-xs font-medium border",
                  report?.agent_analysis?.report
                    ? "bg-success-soft text-success border-success-border"
                    : "bg-surface text-muted-foreground border-border-subtle",
                )}
              >
                {report?.agent_analysis?.report ? "已生成" : "待排查"}
              </span>
            </div>
            <div>
              <div className="text-sm font-semibold text-foreground">
                AI 异常深度诊断报告
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                {selectedDay || "当日"} · 按「原因线索 / 排查项 / 建议动作」三栏结构化呈现诊断结论
              </p>
            </div>
            <div className="flex items-center justify-between border-t border-border-subtle pt-2.5 text-xs font-medium text-foreground">
              <span>点击查看诊断页</span>
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-foreground" />
            </div>
          </button>
        </div>
      </section>
        </>
      )}

      {canInvestigate && investigation.panel}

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
