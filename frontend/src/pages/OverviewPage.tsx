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
  AlertTriangle,
  ArrowUpDown,
  Calendar,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Package,
  Printer,
  RotateCcw,
  ShoppingBag,
  Sparkles,
  Upload,
  Wallet,
} from "lucide-react";
import {
  type AlertItem,
  type DailyMetricRow,
  type FinanceSummary,
  operationsApi,
} from "@/api/operations";
import { FinanceTrendChart } from "@/components/finance/FinanceTrendChart";
import { AppShell } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  { value: "tmall", label: "天猫 (tmall)" },
  { value: "taobao", label: "淘宝 (taobao)" },
  { value: "jd", label: "京东 (jd)" },
  { value: "pdd", label: "拼多多 (pdd)" },
  { value: "douyin", label: "抖音 (douyin)" },
];

const ALERT_STATUS_OPTIONS: { value: AlertItem["status"]; label: string }[] = [
  { value: "pending", label: "待处理" },
  { value: "processing", label: "处理中" },
  { value: "done", label: "已完成" },
  { value: "reviewed", label: "已复核" },
  { value: "ignored", label: "已忽略" },
];

function missingLabel(summary: FinanceSummary | undefined, deps: string[]) {
  if (!summary || !summary.row_count) return "数据未录入";
  const missing = summary.missing_fields || [];
  return deps.some((d) => missing.includes(d)) ? "字段缺失" : "数据未录入";
}

export function OverviewPage() {
  const qc = useQueryClient();
  const [platform, setPlatform] = React.useState("__all__");
  const [selectedDay, setSelectedDay] = React.useState<string>("");
  const [importOpen, setImportOpen] = React.useState(false);
  const [importFile, setImportFile] = React.useState<File | null>(null);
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
      setStatusMsg({ type: "ok", text: "AI 异常排查已完成" });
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
        ? "投放健康达标"
        : "数据不足（暂不判定）";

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
          <code className="rounded bg-surface-subtle px-1.5 py-0.5 font-mono text-xs text-foreground">
            {String(getValue() ?? "—")}
          </code>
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
            销量 <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        meta: { align: "right" },
        cell: ({ getValue }) => formatNumber(getValue<number | null>()),
      },
      {
        accessorKey: "units_change",
        header: "销量较前日",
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
            销售额 <ArrowUpDown className="h-3 w-3" />
          </button>
        ),
        meta: { align: "right" },
        cell: ({ getValue }) => (
          <span className="font-semibold text-foreground">
            {formatNumber(getValue<number | null>())}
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
            <Badge variant={val <= 7 ? "warning" : "default"} className="tabular-nums">
              {val} 天
            </Badge>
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
      setStatusMsg({
        type: "ok",
        text: `日报 (${format.toUpperCase()}) 已导出`,
      });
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
      subtitle="30 天财务保本 ROI 核算与每日经营异常闭环"
      status={statusQuery.data}
      headerRight={
        <div className="flex items-center gap-2">
          <span className="hidden items-center gap-1.5 text-xs font-medium text-muted-foreground sm:inline-flex">
            <Calendar className="h-3.5 w-3.5" />
            经营日期
          </span>
          <Select value={selectedDay} onValueChange={setSelectedDay}>
            <SelectTrigger className="w-[144px] tabular-nums" aria-label="选择经营日期">
              <SelectValue placeholder="选择日期" />
            </SelectTrigger>
            <SelectContent>
              {(datesQuery.data ?? []).map((d) => (
                <SelectItem key={d} value={d} className="tabular-nums">
                  {d}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      }
    >
      <div className="space-y-4">
        {statusMsg && (
          <div
            className={cn(
              "no-print flex items-center justify-between rounded-lg border px-3.5 py-2 text-xs font-medium",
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

        {/* 70 / 30 Asymmetric Workspace Grid (Stripe + Revolut + Churnkey pattern) */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_336px] items-start">
          {/* LEFT MAIN COLUMN: 30-Day Financial Profit & Break-even ROI Dashboard */}
          <Card>
            <CardHeader className="flex-wrap border-b border-border-subtle pb-3.5">
              <div className="flex flex-wrap items-baseline gap-2.5">
                <CardTitle>财务利润与保本 ROI 看板</CardTitle>
                <span className="text-xs text-muted-foreground">
                  最近 30 天 · 确定性核算
                </span>
              </div>
              <div className="no-print flex flex-wrap items-center gap-2">
                <Select value={platform} onValueChange={setPlatform}>
                  <SelectTrigger className="w-[136px]" aria-label="平台筛选">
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
                <Button variant="outline" size="sm" onClick={handleExportFinance}>
                  <Download className="h-3.5 w-3.5" />
                  导出 CSV
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => window.print()}
                >
                  <Printer className="h-3.5 w-3.5" />
                  打印
                </Button>
              </div>
            </CardHeader>

            <CardContent className="space-y-4 pt-4">
              {summary?.loss_making_ad_warning && (
                <div
                  role="alert"
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-danger-border bg-danger-soft px-3.5 py-2.5 text-xs text-danger"
                >
                  <Badge variant="danger">亏本投放预警</Badge>
                  <span>
                    当前推广 ROI（{adRoiText}）低于保本 ROI（{breakevenText}），广告投放处于亏损区间，建议及时核查投放计划或毛利结构。
                  </span>
                </div>
              )}

              {summary?.missing_notice && (
                <div className="flex flex-wrap items-start gap-2.5 rounded-lg border border-warning-border bg-warning-soft px-3.5 py-2.5 text-xs leading-relaxed text-warning">
                  <Badge variant="warning" className="mt-0.5 shrink-0">
                    数据完整性提示
                  </Badge>
                  <span className="flex-1">{summary.missing_notice}</span>
                </div>
              )}

              {/* 2 Hero KPI Cards + 4 Compact Secondary KPI Cards */}
              <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
                <div className="col-span-2 rounded-lg border border-border bg-surface p-4 transition-colors hover:border-border-strong">
                  <div className="text-xs font-medium text-muted-foreground">
                    30 天销售额
                  </div>
                  <div
                    className={cn(
                      "mt-1.5 text-[26px] font-bold tracking-tight tabular-nums leading-none",
                      salesText ? "text-foreground" : "text-warning text-lg",
                    )}
                  >
                    {salesText ?? missingLabel(summary, ["sales"])}
                  </div>
                  <div className="mt-2 text-xs text-muted-foreground tabular-nums">
                    {summary?.row_count
                      ? `统计 ${formatNumber(summary.row_count)} 条经营记录`
                      : "请先导入经营表"}
                  </div>
                </div>

                <div className="col-span-2 rounded-lg border border-border bg-surface p-4 transition-colors hover:border-border-strong">
                  <div className="text-xs font-medium text-muted-foreground">
                    退款金额 / 退款损耗率
                  </div>
                  <div
                    className={cn(
                      "mt-1.5 text-[26px] font-bold tracking-tight tabular-nums leading-none",
                      refundText ? "text-foreground" : "text-warning text-lg",
                    )}
                  >
                    {refundText ?? missingLabel(summary, ["refund_amount"])}
                  </div>
                  <div className="mt-2 text-xs text-muted-foreground tabular-nums">
                    {summary?.refund_rate != null
                      ? `退款损耗率 ${formatPct(summary.refund_rate)}`
                      : `退款损耗率：${missingLabel(summary, ["sales", "refund_amount"])}`}
                  </div>
                </div>

                {/* 4 Compact Secondary Cards */}
                <div className="rounded-lg border border-border-subtle bg-surface-subtle/60 p-3">
                  <div className="text-[11.5px] font-medium text-muted-foreground">
                    毛利 / 毛利率
                  </div>
                  <div
                    className={cn(
                      "mt-1 text-base font-bold tabular-nums",
                      grossText ? "text-foreground" : "text-warning text-sm",
                    )}
                  >
                    {grossText ?? grossMissing}
                  </div>
                  <div className="mt-1 truncate text-[11.5px] text-muted-foreground tabular-nums">
                    {summary?.gross_margin != null
                      ? `毛利率 ${formatPct(summary.gross_margin)}`
                      : `毛利率：${grossMissing}`}
                  </div>
                </div>

                <div
                  className={cn(
                    "rounded-lg border p-3",
                    summary?.net_profit != null && Number(summary.net_profit) < 0
                      ? "border-danger-border bg-danger-soft"
                      : "border-border-subtle bg-surface-subtle/60",
                  )}
                >
                  <div className="text-[11.5px] font-medium text-muted-foreground">
                    净利 / 净利率
                  </div>
                  <div
                    className={cn(
                      "mt-1 text-base font-bold tabular-nums",
                      summary?.net_profit != null && Number(summary.net_profit) < 0
                        ? "text-danger"
                        : netText
                          ? "text-foreground"
                          : "text-warning text-sm",
                    )}
                  >
                    {netText ?? netMissing}
                  </div>
                  <div className="mt-1 truncate text-[11.5px] text-muted-foreground tabular-nums">
                    {summary?.net_margin != null
                      ? `净利率 ${formatPct(summary.net_margin)}`
                      : `净利率：${netMissing}`}
                  </div>
                </div>

                <div
                  className={cn(
                    "rounded-lg border p-3",
                    summary?.loss_making_ad_warning
                      ? "border-danger-border bg-danger-soft"
                      : "border-border-subtle bg-surface-subtle/60",
                  )}
                >
                  <div className="text-[11.5px] font-medium text-muted-foreground">
                    推广费与推广 ROI
                  </div>
                  <div
                    className={cn(
                      "mt-1 text-base font-bold tabular-nums",
                      summary?.loss_making_ad_warning
                        ? "text-danger"
                        : adRoiText
                          ? "text-foreground"
                          : "text-warning text-sm",
                    )}
                  >
                    {adRoiText ?? adRoiMissing}
                  </div>
                  <div className="mt-1 truncate text-[11.5px] text-muted-foreground tabular-nums">
                    {adSpendText
                      ? `推广费 ${adSpendText}`
                      : `推广费：${missingLabel(summary, ["ad_spend"])}`}
                  </div>
                </div>

                <div
                  className={cn(
                    "rounded-lg border p-3",
                    summary?.ad_roi_status === "loss_making"
                      ? "border-danger-border bg-danger-soft"
                      : summary?.ad_roi_status === "healthy"
                        ? "border-success-border bg-success-soft"
                        : "border-border-subtle bg-surface-subtle/60",
                  )}
                >
                  <div className="text-[11.5px] font-medium text-muted-foreground">
                    保本 ROI
                  </div>
                  <div
                    className={cn(
                      "mt-1 text-base font-bold tabular-nums",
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
                  <div className="mt-1 truncate text-[11.5px] text-muted-foreground">
                    {roiStatusText}
                  </div>
                </div>
              </div>

              {/* ECharts Trend Section */}
              <div className="space-y-2.5 pt-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-foreground">
                    营收-利润-广告费趋势
                  </h3>
                  <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                    <span className="inline-flex items-center gap-1.5">
                      <i className="h-2.5 w-2.5 rounded-[3px] border border-blue-400/60 bg-blue-400/30" />
                      销售额
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <i className="h-2.5 w-2.5 rounded-[3px] bg-emerald-500" />
                      毛利
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <i className="h-2.5 w-2.5 rounded-[3px] bg-violet-600" />
                      净利
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <i className="h-2.5 w-2.5 rounded-[3px] bg-amber-500" />
                      广告费
                    </span>
                  </div>
                </div>
                <FinanceTrendChart daily={dailyPoints} />
              </div>
            </CardContent>
          </Card>

          {/* RIGHT OPERATIONS RAIL */}
          <aside className="space-y-3.5">
            {/* Daily Summary 2x2 */}
            <Card>
              <CardHeader className="pb-2.5">
                <CardTitle className="text-[14.5px]">当日经营摘要</CardTitle>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {selectedDay || "—"}
                </span>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-lg border border-border-subtle bg-surface-subtle/60 p-3">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span>异常数</span>
                      <AlertTriangle
                        className={cn(
                          "h-3.5 w-3.5",
                          alerts.length > 0 ? "text-danger" : "text-muted-foreground",
                        )}
                      />
                    </div>
                    <div className="mt-1.5 text-xl font-bold tabular-nums text-foreground">
                      {formatNumber(alerts.length)}
                    </div>
                  </div>

                  <div className="rounded-lg border border-border-subtle bg-surface-subtle/60 p-3">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span>库存异常</span>
                      <Package className="h-3.5 w-3.5 text-success" />
                    </div>
                    <div className="mt-1.5 text-xl font-bold tabular-nums text-foreground">
                      {formatNumber(stockAlertCount)}
                    </div>
                  </div>

                  <div className="rounded-lg border border-border-subtle bg-surface-subtle/60 p-3">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span>当日销量</span>
                      <ShoppingBag className="h-3.5 w-3.5 text-primary" />
                    </div>
                    <div className="mt-1.5 text-xl font-bold tabular-nums text-foreground">
                      {formatNumber(report?.summary?.units)}
                    </div>
                  </div>

                  <div className="rounded-lg border border-border-subtle bg-surface-subtle/60 p-3">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span>当日销售额</span>
                      <Wallet className="h-3.5 w-3.5 text-primary" />
                    </div>
                    <div className="mt-1.5 text-xl font-bold tabular-nums text-foreground">
                      {formatCompactMoney(report?.summary?.sales)}
                    </div>
                  </div>
                </div>

                {report?.summary && (
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle pt-2.5 text-xs text-muted-foreground tabular-nums">
                    <span>访客 {formatNumber(report.summary.visitors)}</span>
                    <span>转化 {formatPct(report.summary.conversion)}</span>
                    <span>退款 {formatPct(report.summary.refund_rate)}</span>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Daily Analysis Actions */}
            <Card className="no-print">
              <CardHeader className="pb-2">
                <CardTitle className="text-[14.5px]">每日分析</CardTitle>
                <Badge variant={alerts.length === 0 ? "success" : "danger"}>
                  {alerts.length === 0 ? "无异常" : `${alerts.length} 项异常`}
                </Badge>
              </CardHeader>
              <CardContent className="space-y-3">
                <p className="text-xs leading-relaxed text-muted-foreground">
                  每天北京时间 {statusQuery.data?.daily_hour ?? 9}:00 自动生成上一经营日日报，也可随时手动触发或发起 AI 排查。
                </p>
                <div className="space-y-2">
                  <Button
                    className="w-full"
                    disabled={!selectedDay || runDailyMutation.isPending}
                    onClick={() => runDailyMutation.mutate()}
                  >
                    <FileText className="h-3.5 w-3.5" />
                    {runDailyMutation.isPending ? "生成中…" : "生成日报"}
                  </Button>
                  <div className="grid grid-cols-2 gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!report || diagnoseMutation.isPending}
                      onClick={() => diagnoseMutation.mutate()}
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {diagnoseMutation.isPending ? "排查中…" : "AI 排查异常"}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!report || resetDailyMutation.isPending}
                      onClick={() => resetDailyMutation.mutate()}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      清空当日结果
                    </Button>
                  </div>
                </div>
              </CardContent>
            </Card>

            {/* Operations Data Import */}
            <Card className="no-print">
              <CardContent className="p-4 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                      <Upload className="h-4 w-4 text-primary" />
                      经营数据导入
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      支持 .csv / .xlsx 分批补齐销售、商品成本、推广费与库存明细。
                    </p>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setImportOpen(true)}
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5" />
                    上传经营表
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => operationsApi.downloadTemplate()}
                  >
                    <Download className="h-3.5 w-3.5" />
                    下载模板
                  </Button>
                </div>
              </CardContent>
            </Card>
          </aside>
        </div>

        {/* BOTTOM FULL-WIDTH: Daily Operations Report + 11-Column TanStack Table */}
        <Card>
          <CardHeader className="flex-wrap border-b border-border-subtle pb-3.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <CardTitle>运营日报与商品经营明细</CardTitle>
              {report?.baseline_start && (
                <span className="text-xs text-muted-foreground tabular-nums">
                  基准期：{report.baseline_start} 起前七日
                </span>
              )}
              {alerts.length === 0 ? (
                <Badge variant="success">
                  <CheckCircle2 className="h-3 w-3" />
                  当前未触发异常
                </Badge>
              ) : (
                <Badge variant="danger">{alerts.length} 项待跟进异常</Badge>
              )}
            </div>
            <div className="no-print flex flex-wrap items-center gap-2">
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
                variant="outline"
                size="sm"
                onClick={() => window.print()}
              >
                <Printer className="h-3.5 w-3.5" />
                打印日报
              </Button>
            </div>
          </CardHeader>

          <CardContent className="space-y-4 pt-4">
            {alerts.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-semibold text-foreground-secondary">
                  异常提醒与闭环跟进
                </div>
                <div className="grid gap-2 md:grid-cols-2">
                  {alerts.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle/50 px-3.5 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Badge
                            variant={
                              item.severity === "high" ? "danger" : "warning"
                            }
                          >
                            {item.label || item.code || "异常"}
                          </Badge>
                          <span className="font-semibold text-foreground">
                            {item.store} · {item.sku}
                          </span>
                        </div>
                        {item.reason && (
                          <p className="mt-1 truncate text-muted-foreground">
                            {item.reason}
                          </p>
                        )}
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
                        <SelectTrigger className="h-7 w-[96px] text-xs">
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
                  ))}
                </div>
              </div>
            )}

            {report?.agent_analysis?.report && (
              <div className="rounded-lg border border-primary-border bg-primary-soft/50 p-3.5 text-xs leading-relaxed text-foreground whitespace-pre-wrap">
                <div className="mb-1.5 font-semibold text-primary">
                  AI 异常诊断结论
                </div>
                {report.agent_analysis.report}
              </div>
            )}

            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  {table.getHeaderGroups().map((hg) => (
                    <tr
                      key={hg.id}
                      className="border-b border-border bg-surface-subtle/80 text-xs font-semibold text-foreground-secondary"
                    >
                      {hg.headers.map((header) => {
                        const align = (
                          header.column.columnDef.meta as { align?: string } | undefined
                        )?.align;
                        return (
                          <th
                            key={header.id}
                            className={cn(
                              "px-3.5 py-2.5 whitespace-nowrap",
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
                        className="px-4 py-10 text-center text-xs text-muted-foreground"
                      >
                        {dailyQuery.isLoading
                          ? "正在加载运营日报…"
                          : "当前经营日暂无明细数据，请点击右侧「生成日报」或上传经营表。"}
                      </td>
                    </tr>
                  ) : (
                    table.getRowModel().rows.map((row) => (
                      <tr
                        key={row.id}
                        className="transition-colors hover:bg-surface-hover/60"
                      >
                        {row.getVisibleCells().map((cell) => {
                          const align = (
                            cell.column.columnDef.meta as { align?: string } | undefined
                          )?.align;
                          return (
                            <td
                              key={cell.id}
                              className={cn(
                                "px-3.5 py-2.5 whitespace-nowrap tabular-nums text-foreground-secondary",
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
          </CardContent>
        </Card>
      </div>

      {/* Upload Dialog */}
      <Dialog open={importOpen} onOpenChange={setImportOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>导入经营数据表</DialogTitle>
            <DialogDescription>
              支持 .csv / .xlsx 格式。每行需含日期、店铺、SKU 和至少一项指标，可分批补齐成本与推广费。
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (importFile) importMutation.mutate(importFile);
            }}
            className="space-y-4"
          >
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-border-strong bg-surface-subtle/50 px-4 py-7 text-center transition-colors hover:bg-surface-hover">
              <Upload className="mb-2 h-6 w-6 text-primary" />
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
