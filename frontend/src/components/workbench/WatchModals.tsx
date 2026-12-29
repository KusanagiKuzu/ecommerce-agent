import * as React from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Check, Copy, ExternalLink, FileText, Loader2, Plus, RefreshCw, X } from "lucide-react";
import type { WatchItem } from "@/api/competitors";
import { workbenchApi, type BootstrapResponse, type MonitorItem, type WatchSnapshot } from "@/api/workbench";
import { MarkdownContent } from "@/components/chat/MarkdownContent";

export interface WatchReportState {
  status: "generating" | "ready";
  content?: string;
  generatedAt?: string;
}

const PLATFORM_LABELS: Record<string, string> = {
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  pdd: "拼多多",
  xiaohongshu: "小红书",
  xhs: "小红书",
};

const FIELD_LABELS: Record<string, string> = {
  title: "商品标题",
  price: "价格",
  promotion: "促销活动",
  promo: "促销活动",
  shop_name: "店铺",
  selling_points: "卖点与属性",
  sku_summary: "规格款式",
  stock: "库存",
  sales: "销量",
  good_ratio: "好评率",
  delivery_from: "发货地",
  main_image: "主图",
};

const KNOWN_DISPLAY_KEYS = new Set([
  "title",
  "price",
  "promotion",
  "promo",
  "shop_name",
  "selling_points",
  "sku_summary",
  "stock",
  "sales",
  "good_ratio",
  "delivery_from",
  "main_image",
]);

function formatDateTime(value?: string): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("zh-CN", { hour12: false });
}

function asText(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function formatChangeLabel(field: string, diff: { before?: unknown; after?: unknown }): string {
  const label = FIELD_LABELS[field] || field;
  if (field === "price") {
    const before = asText(diff.before);
    const after = asText(diff.after);
    return `${label}：${before ? `¥${before}` : "无"} → ${after ? `¥${after}` : "无"}`;
  }
  if (field === "main_image") return `${label}已更新`;
  return `${label}有变动`;
}

function extractSnapshotView(snap: WatchSnapshot) {
  const fields = (snap.fields || {}) as Record<string, unknown>;
  const title = asText(fields.title);
  const price = asText(fields.price);
  const promotion = asText(fields.promotion ?? fields.promo);
  const shopName = asText(fields.shop_name);
  const sellingPoints = asText(fields.selling_points);
  const skuSummary = asText(fields.sku_summary);
  const stockRaw = asText(fields.stock);
  const sales = asText(fields.sales);
  const goodRatio = asText(fields.good_ratio);
  const deliveryFrom = asText(fields.delivery_from);
  const mainImage = asText(fields.main_image);

  const extraFields = Object.entries(fields)
    .filter(([k, v]) => !KNOWN_DISPLAY_KEYS.has(k) && asText(v) !== "")
    .map(([k, v]) => ({ key: k, label: FIELD_LABELS[k] || k, value: asText(v) }));

  const badges = [
    sales ? `销量：${sales}` : "",
    goodRatio ? `好评：${goodRatio}` : "",
    skuSummary ? `规格：${skuSummary}` : "",
    stockRaw ? `库存：${stockRaw}` : "",
    deliveryFrom ? `发货地：${deliveryFrom}` : "",
  ].filter(Boolean);

  const changeBadges = Object.entries(snap.changes || {}).map(([field, diff]) =>
    formatChangeLabel(field, diff || {}),
  );

  return {
    title,
    price,
    promotion,
    shopName,
    sellingPoints,
    mainImage,
    badges,
    extraFields,
    changeBadges,
  };
}

interface WatchDetailModalProps {
  watch: WatchItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  snapshotVersion: number;
  busy: boolean;
  reportState?: WatchReportState;
  onCollect: (watch: WatchItem) => void;
  onGenerateReport: (watch: WatchItem) => void;
  onOpenReport: (watch: WatchItem) => void;
}

export function WatchDetailModal({
  watch,
  open,
  onOpenChange,
  snapshotVersion,
  busy,
  reportState,
  onCollect,
  onGenerateReport,
  onOpenReport,
}: WatchDetailModalProps) {
  const [history, setHistory] = React.useState<WatchSnapshot[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    if (!open || !watch) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    workbenchApi
      .watchHistory(watch.id, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setHistory(res.history || []);
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "快照信息加载失败，请重试");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, watch?.id, snapshotVersion]);

  const latest = history[0] ? extractSnapshotView(history[0]) : null;
  const platformLabel = watch ? PLATFORM_LABELS[watch.platform] || watch.platform || "其他平台" : "";
  const isGenerating = reportState?.status === "generating";
  const hasReport = reportState?.status === "ready" && Boolean(reportState.content);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[1px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-1/2 z-[60] flex h-[min(86vh,760px)] w-[min(92vw,960px)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-[#E6E4DD] bg-white text-[#161614] shadow-2xl"
        >
          {/* 顶部标题栏 */}
          <div className="flex shrink-0 items-start justify-between gap-4 border-b border-[#E6E4DD] bg-[#FAFAF7] px-6 py-4">
            <div className="min-w-0 space-y-1.5">
              <Dialog.Title className="text-base font-semibold leading-snug text-[#161614] break-words">
                {watch?.name || "商品抓取详情"}
              </Dialog.Title>
              <div className="flex flex-wrap items-center gap-2 text-xs text-[#5C5B56]">
                <span className="rounded bg-[#EFECE4] px-2 py-0.5 font-medium text-[#161614]">
                  {platformLabel}
                </span>
                {watch?.product_type && (
                  <span className="rounded border border-[#E6E4DD] bg-white px-2 py-0.5">
                    品类：{watch.product_type}
                  </span>
                )}
                <span className="tabular-nums">共 {history.length} 条快照</span>
                {watch?.url && (
                  <a
                    href={watch.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[#0F5C43] hover:underline"
                  >
                    原商品页
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            </div>
            <Dialog.Close
              aria-label="关闭抓取详情"
              className="shrink-0 rounded-md p-1.5 text-[#5C5B56] hover:bg-[#EFECE4] hover:text-[#161614]"
            >
              <X className="h-4 w-4" strokeWidth={1.7} />
            </Dialog.Close>
          </div>

          {/* 快捷操作栏 */}
          {watch && (
            <div className="flex shrink-0 flex-wrap items-center gap-2.5 border-b border-[#E6E4DD] bg-white px-6 py-3 text-xs">
              <button
                type="button"
                disabled={busy}
                onClick={() => onCollect(watch)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#D5D2C9] bg-white px-3 py-1.5 font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                立即采集
              </button>
              <button
                type="button"
                disabled={busy || isGenerating}
                onClick={() => onGenerateReport(watch)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#D5D2C9] bg-white px-3 py-1.5 font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
              >
                <FileText className="h-3.5 w-3.5" />
                {hasReport ? "重新生成报告" : "生成报告"}
              </button>
              {reportState && (
                <button
                  type="button"
                  disabled={isGenerating}
                  onClick={() => onOpenReport(watch)}
                  className={
                    isGenerating
                      ? "inline-flex cursor-not-allowed items-center gap-1.5 rounded-md border border-[#E0DDD4] bg-[#F2F1EC] px-3 py-1.5 font-medium text-[#8A8882]"
                      : "inline-flex items-center gap-1.5 rounded-md border border-[#0F5C43] bg-[#EBF4F0] px-3 py-1.5 font-medium text-[#0F5C43] hover:bg-[#DFEFE8]"
                  }
                >
                  {isGenerating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  查看报告
                </button>
              )}
              {watch.last_error && (
                <span className="ml-auto text-[#B83B2A]">最近异常：{watch.last_error}</span>
              )}
            </div>
          )}

          {/* 主体滚动区 */}
          <div className="wb-scroll flex-1 overflow-y-auto px-6 py-5 space-y-5">
            {loading ? (
              <div className="flex items-center justify-center gap-2 py-16 text-sm text-[#5C5B56]">
                <Loader2 className="h-4 w-4 animate-spin text-[#0F5C43]" />
                正在读取抓取信息…
              </div>
            ) : error ? (
              <div className="rounded-lg border border-[#F2C4BC] bg-[#FBECE9] p-4 text-sm text-[#B83B2A]">
                {error}
              </div>
            ) : history.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#D5D2C9] bg-[#FAFAF7] py-14 text-center text-sm text-[#5C5B56]">
                暂无抓取到的快照信息，请点击上方「立即采集」获取最新数据。
              </div>
            ) : (
              <>
                {/* 最新一次抓取概览 */}
                {latest && (
                  <section className="rounded-lg border border-[#E6E4DD] bg-[#FAFAF7] p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2 text-xs text-[#5C5B56]">
                      <span className="font-semibold text-[#161614]">最新抓取概览</span>
                      <span className="tabular-nums">
                        采集时间：{formatDateTime(history[0].captured_at)}
                        {history[0].source ? ` · 来源：${history[0].source}` : ""}
                      </span>
                    </div>
                    <div className="flex flex-col sm:flex-row gap-4">
                      {latest.mainImage && (
                        <img
                          src={latest.mainImage}
                          alt={latest.title || watch?.name || "商品主图"}
                          referrerPolicy="no-referrer"
                          className="h-24 w-24 shrink-0 rounded-lg border border-[#E6E4DD] bg-white object-cover"
                        />
                      )}
                      <div className="min-w-0 flex-1 space-y-2.5">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <h4 className="text-sm font-medium leading-snug text-[#161614] break-words">
                            {latest.title || watch?.name}
                          </h4>
                          <span className="font-mono text-xl font-semibold tabular-nums text-[#0F5C43]">
                            {latest.price ? `¥${latest.price}` : "暂未抓到价格"}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          {latest.shopName && (
                            <span className="rounded border border-[#E6E4DD] bg-white px-2 py-0.5 text-[#161614]">
                              店铺：{latest.shopName}
                            </span>
                          )}
                          {latest.promotion && (
                            <span className="rounded border border-[#F0D7A7] bg-[#FDF6E7] px-2 py-0.5 font-medium text-[#8C5A00]">
                              促销：{latest.promotion}
                            </span>
                          )}
                          {latest.badges.map((tag, idx) => (
                            <span
                              key={idx}
                              className="rounded border border-[#E6E4DD] bg-white px-2 py-0.5 text-[#5C5B56]"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                        {latest.sellingPoints && (
                          <div className="rounded-md border border-[#ECEAE2] bg-white px-3 py-2 text-xs leading-relaxed text-[#3F3E39]">
                            <span className="font-medium text-[#161614]">卖点与属性：</span>
                            {latest.sellingPoints}
                          </div>
                        )}
                        {latest.extraFields.length > 0 && (
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                            {latest.extraFields.map((item) => (
                              <div
                                key={item.key}
                                className="rounded border border-[#ECEAE2] bg-white px-2.5 py-1.5 text-[#5C5B56] break-words"
                              >
                                <span className="font-medium text-[#161614]">{item.label}：</span>
                                {item.value}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </section>
                )}

                {/* 历史快照时间线表格 */}
                <section className="space-y-2.5">
                  <h4 className="text-xs font-semibold uppercase tracking-wide text-[#5C5B56]">
                    全部抓取记录（按时间倒序）
                  </h4>
                  <div className="overflow-x-auto rounded-lg border border-[#E6E4DD]">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#E6E4DD] bg-[#F8F7F4] text-[#5C5B56] whitespace-nowrap">
                          <th className="px-3.5 py-2.5 font-medium">采集时间</th>
                          <th className="px-3.5 py-2.5 font-medium">商品标题 / 主图</th>
                          <th className="px-3.5 py-2.5 text-right font-medium">价格</th>
                          <th className="px-3.5 py-2.5 font-medium">店铺</th>
                          <th className="px-3.5 py-2.5 font-medium">促销 / 属性 / 变动</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#ECEAE2]">
                        {history.map((snap) => {
                          const view = extractSnapshotView(snap);
                          return (
                            <tr key={snap.id} className="align-top hover:bg-[#FAFAF7]">
                              <td className="px-3.5 py-3 whitespace-nowrap tabular-nums text-[#5C5B56]">
                                <div>{formatDateTime(snap.captured_at)}</div>
                                {snap.source && (
                                  <div className="mt-0.5 text-[11px] text-[#8A8882]">{snap.source}</div>
                                )}
                              </td>
                              <td className="px-3.5 py-3 min-w-[220px] max-w-[300px]">
                                <div className="flex items-start gap-2.5">
                                  {view.mainImage && (
                                    <img
                                      src={view.mainImage}
                                      alt={view.title || "主图"}
                                      referrerPolicy="no-referrer"
                                      className="h-10 w-10 shrink-0 rounded border border-[#E6E4DD] object-cover"
                                    />
                                  )}
                                  <span className="leading-snug text-[#161614] break-words">
                                    {view.title || "快照记录"}
                                  </span>
                                </div>
                              </td>
                              <td className="px-3.5 py-3 text-right whitespace-nowrap font-mono font-semibold tabular-nums text-[#161614]">
                                {view.price ? `¥${view.price}` : "—"}
                              </td>
                              <td className="px-3.5 py-3 whitespace-nowrap text-[#5C5B56]">
                                {view.shopName || "—"}
                              </td>
                              <td className="px-3.5 py-3 min-w-[240px] space-y-1.5 leading-relaxed text-[#5C5B56]">
                                {view.changeBadges.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {view.changeBadges.map((c, idx) => (
                                      <span
                                        key={idx}
                                        className="rounded border border-[#B8DACB] bg-[#EBF4F0] px-1.5 py-0.5 text-[11px] font-medium text-[#0F5C43]"
                                      >
                                        {c}
                                      </span>
                                    ))}
                                  </div>
                                )}
                                {(view.promotion || view.badges.length > 0) && (
                                  <div className="flex flex-wrap gap-1">
                                    {view.promotion && (
                                      <span className="rounded border border-[#F0D7A7] bg-[#FDF6E7] px-1.5 py-0.5 text-[11px] font-medium text-[#8C5A00]">
                                        促销：{view.promotion}
                                      </span>
                                    )}
                                    {view.badges.map((tag, idx) => (
                                      <span
                                        key={idx}
                                        className="rounded border border-[#E6E4DD] bg-[#F8F7F4] px-1.5 py-0.5 text-[11px]"
                                      >
                                        {tag}
                                      </span>
                                    ))}
                                  </div>
                                )}
                                {view.sellingPoints && (
                                  <div className="break-words text-[#3F3E39]">{view.sellingPoints}</div>
                                )}
                                {view.extraFields.length > 0 && (
                                  <div className="space-y-0.5 text-[11px] text-[#5C5B56]">
                                    {view.extraFields.map((ef) => (
                                      <div key={ef.key} className="break-words">
                                        {ef.label}：{ef.value}
                                      </div>
                                    ))}
                                  </div>
                                )}
                                {!view.promotion &&
                                  view.badges.length === 0 &&
                                  !view.sellingPoints &&
                                  view.extraFields.length === 0 &&
                                  view.changeBadges.length === 0 && <span>—</span>}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              </>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export interface CompareRowItem {
  id?: number;
  watch_id?: number;
  name: string;
  product_type?: string | null;
  platform: string;
  product_id?: string | null;
  url?: string | null;
  price: number | null;
  delta_pct: number | null;
  promo?: string | null;
  main_image?: string | null;
  image?: string | null;
  shop_name?: string | null;
  selling_points?: string | null;
  sku_summary?: string | null;
  stock?: string | number | null;
  sales?: string | number | null;
  good_ratio?: string | null;
  delivery_from?: string | null;
  updated_at?: string | null;
  source?: string | null;
  origin_type?: "local_watch" | "external_mcp" | "upstream" | string;
  is_external?: boolean;
  detail_pending_task?: string | null;
  detail_message?: string | null;
  snapshot_fields?: Record<string, unknown>;
}

interface AddWatchModalProps {
  item: CompareRowItem | null;
  defaultType: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (watch: BootstrapResponse["watches"][number], message: string) => void;
}

export function AddWatchModal({
  item,
  defaultType,
  open,
  onOpenChange,
  onSaved,
}: AddWatchModalProps) {
  const [productType, setProductType] = React.useState("");
  const [name, setName] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    if (!open || !item) return;
    setProductType((item.product_type || defaultType || "未分类").trim());
    setName((item.name || "").trim());
    setError("");
    setSaving(false);
  }, [open, item, defaultType]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!item || saving) return;
    const cleanType = productType.trim();
    const cleanName = name.trim();
    if (!cleanType || !cleanName) {
      setError("请填写商品类型（自定义分组）和商品名称");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await workbenchApi.addWatch({
        name: cleanName,
        product_type: cleanType,
        platform: item.platform || "",
        product_id: String(item.product_id || ""),
        url: item.url || "",
        initial_snapshot: item.snapshot_fields,
      });
      onSaved(
        {
          id: res.watch_id,
          name: cleanName,
          platform: item.platform || "",
          product_type: cleanType,
          product_id: String(item.product_id || ""),
          url: item.url || "",
          active: true,
        },
        res.already_watched ? `「${cleanName}」已在监控清单中` : `已加入监控清单：${cleanName}`,
      );
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加入监控失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  }

  const platformLabel = item ? PLATFORM_LABELS[item.platform] || item.platform || "其他平台" : "";

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/35 backdrop-blur-[1px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-1/2 z-[60] w-[min(92vw,520px)] -translate-x-1/2 -translate-y-1/2 rounded-xl border border-[#E6E4DD] bg-white p-6 text-[#161614] shadow-2xl"
        >
          <div className="flex items-start justify-between gap-3 border-b border-[#E6E4DD] pb-3.5">
            <div>
              <Dialog.Title className="text-base font-semibold text-[#161614]">
                加入竞品监控快照
              </Dialog.Title>
              <p className="mt-1 text-xs text-[#5C5B56]">
                确认分类命名与商品名称后，将连同当前抓取详情一起存入「工具箱 → 监控清单」。
              </p>
            </div>
            <Dialog.Close
              aria-label="关闭加入监控窗口"
              className="rounded-md p-1 text-[#5C5B56] hover:bg-[#EFECE4] hover:text-[#161614]"
            >
              <X className="h-4 w-4" strokeWidth={1.7} />
            </Dialog.Close>
          </div>

          <form onSubmit={handleSubmit} className="mt-4 space-y-4 text-xs">
            <label className="block space-y-1.5">
              <span className="font-medium text-[#161614]">商品类型 / 自定义命名</span>
              <input
                type="text"
                required
                maxLength={120}
                value={productType}
                onChange={(e) => setProductType(e.target.value)}
                placeholder="例如：无线鼠标、便携小风扇、竞品主力款"
                className="w-full rounded-md border border-[#D5D2C9] bg-white px-3 py-2 text-sm text-[#161614] outline-none focus:border-[#0F5C43]"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="font-medium text-[#161614]">商品名称</span>
              <input
                type="text"
                required
                maxLength={180}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="请输入监控清单中显示的商品名称"
                className="w-full rounded-md border border-[#D5D2C9] bg-white px-3 py-2 text-sm text-[#161614] outline-none focus:border-[#0F5C43]"
              />
            </label>

            {item && (
              <div className="rounded-md border border-[#ECEAE2] bg-[#FAFAF7] px-3 py-2.5 text-[11px] text-[#5C5B56] space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-[#EFECE4] px-1.5 py-0.5 font-medium text-[#161614]">
                    {platformLabel}
                  </span>
                  {typeof item.price === "number" && (
                    <span className="font-mono font-semibold text-[#0F5C43]">
                      ¥{item.price.toFixed(2)}
                    </span>
                  )}
                  {item.shop_name && <span>店铺：{item.shop_name}</span>}
                </div>
                {item.url && (
                  <div className="truncate text-[#8A8882]" title={item.url}>
                    链接：{item.url}
                  </div>
                )}
              </div>
            )}

            {error && (
              <p role="alert" className="text-xs text-[#B83B2A]">
                {error}
              </p>
            )}

            <div className="flex items-center justify-end gap-2 border-t border-[#E6E4DD] pt-3.5">
              <button
                type="button"
                disabled={saving}
                onClick={() => onOpenChange(false)}
                className="rounded-md border border-[#D5D2C9] bg-white px-3.5 py-2 text-xs font-medium text-[#5C5B56] hover:bg-[#F8F7F4] disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={saving || !productType.trim() || !name.trim()}
                className="inline-flex items-center gap-1.5 rounded-md bg-[#0F5C43] px-4 py-2 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {saving ? "保存中…" : "确认加入监控"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

interface CompareItemListProps {
  rows: CompareRowItem[];
  keyword: string;
  watches: BootstrapResponse["watches"];
  busy: boolean;
  onRememberWatch: (watch: BootstrapResponse["watches"][number]) => void;
}

export function CompareItemList({
  rows,
  keyword,
  watches,
  busy,
  onRememberWatch,
}: CompareItemListProps) {
  const [addingItem, setAddingItem] = React.useState<CompareRowItem | null>(null);
  const [notice, setNotice] = React.useState("");
  const [overrides, setOverrides] = React.useState<Record<string, Partial<CompareRowItem>>>({});
  const [fetchingKey, setFetchingKey] = React.useState<string>("");

  React.useEffect(() => {
    setOverrides({});
  }, [rows]);

  const rowKey = (row: CompareRowItem, idx: number) => `${row.platform}-${row.product_id || row.name}-${idx}`;
  const autoPolledRef = React.useRef<Record<string, number>>({});

  React.useEffect(() => {
    autoPolledRef.current = {};
  }, [rows]);

  // 对后端返回 pending_task 的外部商品自动 0 积分续查（最多 6 次，每次间隔 6 秒），无需手动反复点击
  React.useEffect(() => {
    if (fetchingKey) return;
    let target: { row: CompareRowItem; key: string } | null = null;
    for (let idx = 0; idx < rows.length; idx++) {
      const baseRow = rows[idx];
      const key = rowKey(baseRow, idx);
      const merged = overrides[key] ? { ...baseRow, ...overrides[key] } : baseRow;
      if (
        merged.is_external &&
        merged.detail_pending_task &&
        (typeof merged.price !== "number" || !(merged.main_image || merged.image)) &&
        (autoPolledRef.current[key] ?? 0) < 6
      ) {
        target = { row: merged, key };
        break;
      }
    }
    if (!target) return;
    const { row, key } = target;
    const timer = window.setTimeout(() => {
      autoPolledRef.current[key] = (autoPolledRef.current[key] ?? 0) + 1;
      void handleFetchRowDetail(row, key);
    }, 6000);
    return () => window.clearTimeout(timer);
  }, [rows, overrides, fetchingKey]);

  async function handleFetchRowDetail(row: CompareRowItem, key: string) {
    if (fetchingKey) return;
    setFetchingKey(key);
    setNotice("");
    try {
      const res = await workbenchApi.fetchItemDetail({
        platform: row.platform,
        product_id: String(row.product_id || ""),
        url: row.url || "",
        name: row.name,
        pending_task: row.detail_pending_task || undefined,
        prefer_official: true,
        list_title: row.name,
        list_price: row.price,
      });
      if (res.status === "done" && res.data) {
        const d = res.data as unknown as Record<string, unknown>;
        const mergedImg = (d.main_image || d.image || d.image_url || row.main_image || row.image || null) as string | null;
        const mergedPrice = typeof d.price === "number" ? d.price : row.price;
        const mergedPromo = (d.promo || d.promotion || row.promo || "") as string;
        const mergedShop = (d.shop_name || row.shop_name || null) as string | null;
        const mergedPoints = (d.selling_points || row.selling_points || null) as string | null;
        const mergedSku = (d.sku_summary || row.sku_summary || null) as string | null;
        const mergedStock = (d.stock ?? row.stock ?? null) as string | number | null;
        const mergedSales = (d.sales ?? row.sales ?? null) as string | number | null;
        const mergedGood = (d.good_ratio || row.good_ratio || null) as string | null;
        const mergedDelivery = (d.delivery_from || row.delivery_from || null) as string | null;
        const nextSnap: Record<string, unknown> = {
          ...(row.snapshot_fields || {}),
          title: row.name,
          ...(mergedPrice != null ? { price: mergedPrice } : {}),
          ...(mergedPromo ? { promotion: mergedPromo } : {}),
          ...(mergedImg ? { main_image: mergedImg } : {}),
          ...(mergedShop ? { shop_name: mergedShop } : {}),
          ...(mergedPoints ? { selling_points: mergedPoints } : {}),
          ...(mergedSku ? { sku_summary: mergedSku } : {}),
          ...(mergedStock != null && mergedStock !== "" ? { stock: mergedStock } : {}),
          ...(mergedSales != null && mergedSales !== "" ? { sales: mergedSales } : {}),
          ...(mergedGood ? { good_ratio: mergedGood } : {}),
          ...(mergedDelivery ? { delivery_from: mergedDelivery } : {}),
        };
        setOverrides((prev) => ({
          ...prev,
          [key]: {
            main_image: mergedImg,
            image: mergedImg,
            price: mergedPrice,
            promo: mergedPromo,
            shop_name: mergedShop,
            selling_points: mergedPoints,
            sku_summary: mergedSku,
            stock: mergedStock,
            sales: mergedSales,
            good_ratio: mergedGood,
            delivery_from: mergedDelivery,
            detail_pending_task: null,
            detail_message: null,
            snapshot_fields: nextSnap,
          },
        }));
        setNotice(`已补齐「${row.name}」的完整详情`);
      } else {
        setOverrides((prev) => ({
          ...prev,
          [key]: {
            ...(prev[key] || {}),
            detail_pending_task: res.pending_task || row.detail_pending_task || null,
            detail_message: res.message || "详情暂未就绪，请稍后重试",
          },
        }));
        setNotice(res.message || "详情暂未就绪，请稍后重试");
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "详情补抓失败，请重试");
    } finally {
      setFetchingKey("");
    }
  }

  const isWatched = (row: CompareRowItem) => {
    if (!row.is_external) return true;
    return watches.some(
      (w) =>
        (row.url && w.url === row.url) ||
        (row.product_id && w.product_id === row.product_id && w.platform === row.platform),
    );
  };

  return (
    <div className="space-y-3">
      {notice && (
        <p role="status" className="rounded-md border border-[#B8DACB] bg-[#EBF4F0] px-3 py-2 text-xs text-[#0F5C43]">
          {notice}
        </p>
      )}
      <div className="divide-y divide-[#E6E4DD]">
        {rows.map((baseRow, idx) => {
          const key = rowKey(baseRow, idx);
          const row = overrides[key] ? { ...baseRow, ...overrides[key] } : baseRow;
          const img = row.main_image || row.image || "";
          const platformLabel = PLATFORM_LABELS[row.platform] || row.platform || "其他平台";
          const external = Boolean(row.is_external);
          const watched = isWatched(row);
          const missingDetail = external && (typeof row.price !== "number" || !img);
          const isFetchingThis = fetchingKey === key;
          const stockText =
            row.stock != null && String(row.stock).trim() !== "" ? `库存 ${row.stock}` : "";
          const metricTags = [
            row.sales != null && String(row.sales).trim() !== "" ? `销量：${row.sales}` : "",
            row.good_ratio ? `好评：${row.good_ratio}` : "",
            row.sku_summary ? `规格：${row.sku_summary}` : "",
            stockText,
            row.delivery_from ? `发货地：${row.delivery_from}` : "",
          ].filter(Boolean);
          const hasPromo = Boolean(row.promo && row.promo !== "暂无活动");

          return (
            <div key={`${row.product_id || row.name}-${idx}`} className="py-3.5 first:pt-1 last:pb-1 space-y-2">
              <div className="flex items-start gap-3">
                {img ? (
                  <img
                    src={img}
                    alt={row.name}
                    referrerPolicy="no-referrer"
                    className="h-14 w-14 shrink-0 rounded-md border border-[#E6E4DD] bg-white object-cover"
                  />
                ) : (
                  <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-md border border-dashed border-[#D5D2C9] bg-[#FAFAF7] text-[11px] text-[#8A8882]">
                    无图
                  </div>
                )}

                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span
                          className={
                            external
                              ? "rounded border border-[#F0D7A7] bg-[#FDF6E7] px-1.5 py-0.5 font-medium text-[#8C5A00]"
                              : "rounded border border-[#B8DACB] bg-[#EBF4F0] px-1.5 py-0.5 font-medium text-[#0F5C43]"
                          }
                        >
                          {external ? "外部实时" : "本地监控"}
                        </span>
                        <span className="rounded bg-[#EFECE4] px-1.5 py-0.5 font-medium text-[#5C5B56]">
                          {platformLabel}
                        </span>
                        {row.shop_name && (
                          <span className="text-[#5C5B56]">店铺：{row.shop_name}</span>
                        )}
                        {row.updated_at && (
                          <span className="text-[#8A8882]">{row.updated_at}</span>
                        )}
                      </div>

                      {row.url ? (
                        <a
                          href={row.url}
                          target="_blank"
                          rel="noreferrer"
                          className="group inline-flex items-start gap-1 text-[13px] font-medium leading-snug text-[#161614] hover:text-[#0F5C43] hover:underline break-words"
                          title="点击跳转到商品网页"
                        >
                          <span>{row.name}</span>
                          <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A8882] group-hover:text-[#0F5C43]" />
                        </a>
                      ) : (
                        <div className="text-[13px] font-medium leading-snug text-[#161614] break-words">
                          {row.name}
                        </div>
                      )}
                    </div>

                    <div className="shrink-0 text-right space-y-1">
                      <div className="flex items-baseline justify-end gap-2">
                        <span className="font-mono text-sm font-semibold tabular-nums text-[#161614]">
                          {typeof row.price === "number" ? `¥${row.price.toFixed(2)}` : "未标价"}
                        </span>
                        <span className="font-mono text-xs tabular-nums">
                          {typeof row.delta_pct === "number" ? (
                            <span
                              className={
                                row.delta_pct < 0
                                  ? "text-[#B83B2A]"
                                  : row.delta_pct > 0
                                    ? "text-[#0F5C43]"
                                    : "text-[#8A8882]"
                              }
                            >
                              {row.delta_pct > 0 ? `+${row.delta_pct}%` : `${row.delta_pct}%`}
                            </span>
                          ) : (
                            <span className="text-[#8A8882]">—</span>
                          )}
                        </span>
                      </div>

                      {external && (
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          {missingDetail && (row.product_id || row.url) && (
                            <button
                              type="button"
                              disabled={busy || Boolean(fetchingKey)}
                              onClick={() => void handleFetchRowDetail(row, key)}
                              className="inline-flex items-center gap-1 rounded border border-[#D5D2C9] bg-[#FAFAF7] px-2 py-1 text-[11px] font-medium text-[#5C5B56] hover:border-[#0F5C43] hover:text-[#0F5C43] disabled:opacity-40"
                            >
                              {isFetchingThis ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <RefreshCw className="h-3 w-3" />
                              )}
                              {isFetchingThis
                                ? "拉取中…"
                                : row.detail_pending_task
                                  ? "继续拉取详情"
                                  : "补抓详情"}
                            </button>
                          )}
                          {watched ? (
                            <span className="inline-flex items-center gap-1 rounded border border-[#B8DACB] bg-[#EBF4F0] px-2 py-0.5 text-[11px] font-medium text-[#0F5C43]">
                              <Check className="h-3 w-3" />
                              已加入监控
                            </span>
                          ) : (
                            <button
                              type="button"
                              disabled={busy || (!row.url && !row.product_id)}
                              onClick={() => setAddingItem(row)}
                              className="inline-flex items-center gap-1 rounded border border-[#D5D2C9] bg-white px-2.5 py-1 text-[11px] font-medium text-[#161614] hover:border-[#0F5C43] hover:text-[#0F5C43] disabled:opacity-40"
                            >
                              <Plus className="h-3 w-3" />
                              加入监控
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </div>

                  {(hasPromo || metricTags.length > 0) && (
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                      {hasPromo && (
                        <span className="rounded border border-[#F0D7A7] bg-[#FDF6E7] px-2 py-0.5 font-medium text-[#8C5A00]">
                          促销：{row.promo}
                        </span>
                      )}
                      {metricTags.map((tag, ti) => (
                        <span
                          key={ti}
                          className="rounded border border-[#E6E4DD] bg-[#F8F7F4] px-2 py-0.5 tabular-nums text-[#5C5B56]"
                        >
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}

                  {row.selling_points && (
                    <div className="rounded border border-[#ECEAE2] bg-[#FAFAF7] px-2.5 py-1.5 text-xs leading-relaxed text-[#3F3E39] break-words">
                      <span className="font-medium text-[#161614]">卖点与属性：</span>
                      {row.selling_points}
                    </div>
                  )}
                  {missingDetail && row.detail_message && (
                    <div className="text-[11px] text-[#8C5A00]">
                      详情状态：{row.detail_message}
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <AddWatchModal
        item={addingItem}
        defaultType={keyword}
        open={Boolean(addingItem)}
        onOpenChange={(open) => {
          if (!open) setAddingItem(null);
        }}
        onSaved={(watch, msg) => {
          onRememberWatch(watch);
          setNotice(msg);
        }}
      />
    </div>
  );
}

interface WatchReportModalProps {
  watch: WatchItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  reportState?: WatchReportState;
  onRegenerate: (watch: WatchItem) => void;
}

export function WatchReportModal({
  watch,
  open,
  onOpenChange,
  reportState,
  onRegenerate,
}: WatchReportModalProps) {
  const [copied, setCopied] = React.useState(false);

  React.useEffect(() => {
    setCopied(false);
  }, [watch?.id, reportState?.content, open]);

  const isGenerating = reportState?.status === "generating";
  const content = reportState?.content || "";
  const platformLabel = watch ? PLATFORM_LABELS[watch.platform] || watch.platform || "其他平台" : "";

  async function handleCopy() {
    if (!content) return;
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[65] bg-black/40 backdrop-blur-[1px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-1/2 z-[70] flex h-[min(86vh,780px)] w-[min(92vw,900px)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border border-[#E6E4DD] bg-white text-[#161614] shadow-2xl"
        >
          {/* 顶部标题栏 */}
          <div className="flex shrink-0 items-start justify-between gap-4 border-b border-[#E6E4DD] bg-[#FAFAF7] px-6 py-4">
            <div className="min-w-0 space-y-1">
              <Dialog.Title className="text-base font-semibold leading-snug text-[#161614] break-words">
                {watch ? `${watch.name} · 监控分析报告` : "监控分析报告"}
              </Dialog.Title>
              <div className="flex flex-wrap items-center gap-2 text-xs text-[#5C5B56]">
                {platformLabel && (
                  <span className="rounded bg-[#EFECE4] px-2 py-0.5 font-medium text-[#161614]">
                    {platformLabel}
                  </span>
                )}
                {reportState?.generatedAt && (
                  <span className="tabular-nums">生成时间：{reportState.generatedAt}</span>
                )}
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                disabled={!content || isGenerating}
                onClick={handleCopy}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#D5D2C9] bg-white px-3 py-1.5 text-xs font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-[#0F5C43]" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "已复制" : "复制报告"}
              </button>
              {watch && (
                <button
                  type="button"
                  disabled={isGenerating}
                  onClick={() => onRegenerate(watch)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#D5D2C9] bg-white px-3 py-1.5 text-xs font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
                >
                  {isGenerating ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  重新生成
                </button>
              )}
              <Dialog.Close
                aria-label="关闭报告窗口"
                className="rounded-md p-1.5 text-[#5C5B56] hover:bg-[#EFECE4] hover:text-[#161614]"
              >
                <X className="h-4 w-4" strokeWidth={1.7} />
              </Dialog.Close>
            </div>
          </div>

          {/* 报告正文滚动区 */}
          <div className="wb-scroll flex-1 overflow-y-auto px-7 py-6">
            {isGenerating ? (
              <div className="flex flex-col items-center justify-center gap-3 py-20 text-sm text-[#5C5B56]">
                <Loader2 className="h-6 w-6 animate-spin text-[#0F5C43]" />
                <span>正在结合历史快照生成监控分析报告，请稍候…</span>
              </div>
            ) : content ? (
              <div className="max-w-none text-sm leading-relaxed text-[#161614]">
                <MarkdownContent content={content} />
              </div>
            ) : (
              <div className="py-16 text-center text-sm text-[#5C5B56]">
                暂无报告内容，请先点击「生成报告」。
              </div>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

interface WatchMonitorItemCardProps {
  item: MonitorItem;
  busy: boolean;
  setBusy: (value: boolean) => void;
  onUpdateHistory: (watchId: number, history: WatchSnapshot[]) => void;
}

export function WatchMonitorItemCard({
  item,
  busy,
  setBusy,
  onUpdateHistory,
}: WatchMonitorItemCardProps) {
  const history = item.history || [];
  const latest = history[0] ? extractSnapshotView(history[0]) : null;
  const platformLabel = PLATFORM_LABELS[item.platform] || item.platform || "其他平台";
  const [notice, setNotice] = React.useState("");
  const [reportState, setReportState] = React.useState<WatchReportState>();
  const [reportOpen, setReportOpen] = React.useState(false);

  const isGenerating = reportState?.status === "generating";
  const hasReport = reportState?.status === "ready" && Boolean(reportState.content);

  async function handleCollect() {
    setBusy(true);
    setNotice("正在采集最新快照…");
    try {
      const result = await workbenchApi.collectWatch(item.watch_id);
      if (result.history) {
        onUpdateHistory(item.watch_id, result.history);
      }
      setNotice(result.detail || "已完成采集");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "采集失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  async function handleGenerateReport() {
    const prev = reportState;
    setReportState({ status: "generating", content: prev?.content, generatedAt: prev?.generatedAt });
    setNotice("正在生成单品变动报告…");
    try {
      const result = await workbenchApi.watchReport(item.watch_id);
      setReportState({
        status: "ready",
        content: result.report,
        generatedAt: new Date().toLocaleString("zh-CN", { hour12: false }),
      });
      setNotice("单品变动报告已生成，点击「查看报告」阅读全文");
    } catch (error) {
      setReportState(prev?.content ? { status: "ready", content: prev.content, generatedAt: prev.generatedAt } : undefined);
      setNotice(error instanceof Error ? error.message : "生成变动报告失败，请稍后重试");
    }
  }

  const pseudoWatch: WatchItem = {
    id: item.watch_id,
    name: item.name,
    platform: item.platform,
    product_type: "",
    product_id: "",
    url: item.url || "",
    active: item.active,
    last_error: null,
  };

  return (
    <section className="min-w-0 space-y-4 border-b border-[#E6E4DD] py-4 first:pt-1 last:border-b-0 last:pb-1 text-xs leading-relaxed">
      {/* 最新抓取概览（主图 + 价格 + 店铺 + 促销 + 属性 + 卖点） */}
      <div className="rounded-lg border border-[#E6E4DD] bg-[#FAFAF7] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#5C5B56]">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-[#EFECE4] px-2 py-0.5 font-medium text-[#161614]">
              {platformLabel}
            </span>
            <span
              className={
                item.active
                  ? "rounded border border-[#B8DACB] bg-[#EBF4F0] px-2 py-0.5 font-medium text-[#0F5C43]"
                  : "rounded border border-[#E6E4DD] bg-white px-2 py-0.5 text-[#8A8882]"
              }
            >
              {item.active ? "监控中" : "已暂停巡检"}
            </span>
            <span className="tabular-nums">共 {history.length} 条快照</span>
          </div>
          {history[0]?.captured_at && (
            <span className="tabular-nums text-[#8A8882]">
              最新采集：{formatDateTime(history[0].captured_at)}
              {history[0].source ? ` · ${history[0].source}` : ""}
            </span>
          )}
        </div>

        <div className="flex flex-col sm:flex-row gap-3.5">
          {latest?.mainImage ? (
            <img
              src={latest.mainImage}
              alt={latest.title || item.name}
              referrerPolicy="no-referrer"
              className="h-20 w-20 shrink-0 rounded-lg border border-[#E6E4DD] bg-white object-cover"
            />
          ) : (
            <div className="flex h-20 w-20 shrink-0 items-center justify-center rounded-lg border border-dashed border-[#D5D2C9] bg-white text-[11px] text-[#8A8882]">
              无图
            </div>
          )}

          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer"
                  className="group inline-flex items-start gap-1 text-sm font-medium leading-snug text-[#161614] hover:text-[#0F5C43] hover:underline break-words"
                >
                  <span>{latest?.title || item.name}</span>
                  <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A8882] group-hover:text-[#0F5C43]" />
                </a>
              ) : (
                <h4 className="break-words text-sm font-medium leading-snug text-[#161614]">
                  {latest?.title || item.name}
                </h4>
              )}
              <span className="shrink-0 font-mono text-lg font-semibold tabular-nums text-[#0F5C43]">
                {latest?.price ? `¥${latest.price}` : "暂未抓到价格"}
              </span>
            </div>

            {latest && (
              <>
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  {latest.shopName && (
                    <span className="rounded border border-[#E6E4DD] bg-white px-2 py-0.5 text-[#161614]">
                      店铺：{latest.shopName}
                    </span>
                  )}
                  {latest.promotion && (
                    <span className="rounded border border-[#F0D7A7] bg-[#FDF6E7] px-2 py-0.5 font-medium text-[#8C5A00]">
                      促销：{latest.promotion}
                    </span>
                  )}
                  {latest.badges.map((tag, idx) => (
                    <span
                      key={idx}
                      className="rounded border border-[#E6E4DD] bg-white px-2 py-0.5 tabular-nums text-[#5C5B56]"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
                {latest.sellingPoints && (
                  <div className="rounded-md border border-[#ECEAE2] bg-white px-3 py-2 text-xs leading-relaxed text-[#3F3E39] break-words">
                    <span className="font-medium text-[#161614]">卖点与属性：</span>
                    {latest.sellingPoints}
                  </div>
                )}
                {latest.extraFields.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-[11px]">
                    {latest.extraFields.map((ef) => (
                      <div
                        key={ef.key}
                        className="rounded border border-[#ECEAE2] bg-white px-2.5 py-1 text-[#5C5B56] break-words"
                      >
                        <span className="font-medium text-[#161614]">{ef.label}：</span>
                        {ef.value}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* 操作按钮区 */}
        <div className="flex flex-wrap items-center gap-2 border-t border-[#ECEAE2] pt-3">
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleCollect()}
            className="inline-flex items-center gap-1.5 rounded border border-[#D5D2C9] bg-white px-3 py-1.5 text-xs font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            立即采集
          </button>
          <button
            type="button"
            disabled={busy || isGenerating || !history.length}
            onClick={() => void handleGenerateReport()}
            className="inline-flex items-center gap-1.5 rounded border border-[#D5D2C9] bg-white px-3 py-1.5 text-xs font-medium text-[#161614] hover:bg-[#F8F7F4] disabled:opacity-50"
          >
            <FileText className="h-3.5 w-3.5" />
            {hasReport ? "重新生成报告" : "生成变动报告"}
          </button>
          {reportState && (
            <button
              type="button"
              disabled={isGenerating}
              onClick={() => setReportOpen(true)}
              className={
                isGenerating
                  ? "inline-flex cursor-not-allowed items-center gap-1.5 rounded border border-[#E0DDD4] bg-[#F2F1EC] px-3 py-1.5 text-xs font-medium text-[#8A8882]"
                  : "inline-flex items-center gap-1.5 rounded border border-[#0F5C43] bg-[#EBF4F0] px-3 py-1.5 text-xs font-medium text-[#0F5C43] hover:bg-[#DFEFE8]"
              }
            >
              {isGenerating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              查看报告
            </button>
          )}
          {notice && (
            <span role="status" className="text-xs text-[#5C5B56]">
              {notice}
            </span>
          )}
        </div>
      </div>

      {/* 完整历史快照表（与工具箱详情弹窗字段一致） */}
      {history.length > 0 ? (
        <div className="overflow-x-auto rounded-lg border border-[#E6E4DD]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#E6E4DD] bg-[#F8F7F4] text-[#5C5B56] whitespace-nowrap">
                <th className="px-3 py-2 font-medium">采集时间</th>
                <th className="px-3 py-2 font-medium">商品标题 / 主图</th>
                <th className="px-3 py-2 text-right font-medium">价格</th>
                <th className="px-3 py-2 font-medium">店铺</th>
                <th className="px-3 py-2 font-medium">促销 / 属性 / 卖点 / 变动</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ECEAE2]">
              {history.map((snap) => {
                const view = extractSnapshotView(snap);
                return (
                  <tr key={snap.id} className="align-top hover:bg-[#FAFAF7]">
                    <td className="px-3 py-2.5 whitespace-nowrap tabular-nums text-[#5C5B56]">
                      <div>{formatDateTime(snap.captured_at)}</div>
                      {snap.source && (
                        <div className="mt-0.5 text-[11px] text-[#8A8882]">{snap.source}</div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 min-w-[200px] max-w-[280px]">
                      <div className="flex items-start gap-2">
                        {view.mainImage && (
                          <img
                            src={view.mainImage}
                            alt={view.title || "主图"}
                            referrerPolicy="no-referrer"
                            className="h-10 w-10 shrink-0 rounded border border-[#E6E4DD] object-cover"
                          />
                        )}
                        <span className="leading-snug text-[#161614] break-words">
                          {view.title || "快照记录"}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap font-mono font-semibold tabular-nums text-[#161614]">
                      {view.price ? `¥${view.price}` : "—"}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-[#5C5B56]">
                      {view.shopName || "—"}
                    </td>
                    <td className="px-3 py-2.5 min-w-[220px] space-y-1.5 leading-relaxed text-[#5C5B56]">
                      {view.changeBadges.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {view.changeBadges.map((c, idx) => (
                            <span
                              key={idx}
                              className="rounded border border-[#B8DACB] bg-[#EBF4F0] px-1.5 py-0.5 text-[11px] font-medium text-[#0F5C43]"
                            >
                              {c}
                            </span>
                          ))}
                        </div>
                      )}
                      {(view.promotion || view.badges.length > 0) && (
                        <div className="flex flex-wrap gap-1">
                          {view.promotion && (
                            <span className="rounded border border-[#F0D7A7] bg-[#FDF6E7] px-1.5 py-0.5 text-[11px] font-medium text-[#8C5A00]">
                              促销：{view.promotion}
                            </span>
                          )}
                          {view.badges.map((tag, idx) => (
                            <span
                              key={idx}
                              className="rounded border border-[#E6E4DD] bg-[#F8F7F4] px-1.5 py-0.5 text-[11px]"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      )}
                      {view.sellingPoints && (
                        <div className="break-words text-[#3F3E39]">{view.sellingPoints}</div>
                      )}
                      {view.extraFields.length > 0 && (
                        <div className="space-y-0.5 text-[11px] text-[#5C5B56]">
                          {view.extraFields.map((ef) => (
                            <div key={ef.key} className="break-words">
                              {ef.label}：{ef.value}
                            </div>
                          ))}
                        </div>
                      )}
                      {!view.promotion &&
                        view.badges.length === 0 &&
                        !view.sellingPoints &&
                        view.extraFields.length === 0 &&
                        view.changeBadges.length === 0 && <span>—</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-[#8A8882]">暂无快照，可点击上方「立即采集」获取最新数据。</p>
      )}

      <WatchReportModal
        watch={pseudoWatch}
        open={reportOpen}
        onOpenChange={setReportOpen}
        reportState={reportState}
        onRegenerate={() => void handleGenerateReport()}
      />
    </section>
  );
}
