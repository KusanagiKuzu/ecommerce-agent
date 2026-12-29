import { OnboardingTour, type TourStep } from "@/components/workbench/OnboardingTour";
import { ChatComposer, MAX_IMAGES } from "@/components/workbench/ChatComposer";
import { ConfirmDialog, useConfirm } from "@/components/workbench/ConfirmDialog";
import { DragCardGhost } from "@/components/workbench/DragCardGhost";
import { PlanConfirmBar, type PlanGateState } from "@/components/workbench/PlanConfirmBar";
import { PlanDraftCard, type PlanDraftState } from "@/components/workbench/PlanDraftCard";
import { SettingsDrawer } from "@/components/workbench/SettingsDrawer";
import { CompareItemList, WatchDetailModal, WatchMonitorItemCard, WatchReportModal, type CompareRowItem, type WatchReportState } from "@/components/workbench/WatchModals";
import * as React from "react";
import { motion } from "motion/react";
import { ChatMessageMotion, WB_EASE, WorkbenchMotionRoot } from "@/components/workbench/WorkbenchMotion";
import { WorkbenchNumber } from "@/components/workbench/WorkbenchNumber";
import { MarketTrendCard, metrics, type Metric } from "@/components/workbench/MarketTrendCard";
import { WorkbenchSkeleton } from "@/components/workbench/WorkbenchSkeleton";
import "@/components/workbench/workbench-motion.css";
import * as Dialog from "@radix-ui/react-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import { useNavigate } from "react-router-dom";
import type { TaskList, TaskSummary } from "@/api/taskCenter";
import type { WatchItem } from "@/api/competitors";
import type { CopyDraftResult } from "@/api/aiWorkspace";
import {
  Activity,
  AlertCircle,
  ArrowDown,
  ArrowUp,
  BarChart2,
  Compass,
  GripVertical,
  Layers,
  LayoutGrid,
  Loader2,
  MessageSquare,
  Package,
  Pencil,
  Search,
  Undo2,
  Play,
  Plus,
  RotateCw,
  Settings,
  SlidersHorizontal,
  TrendingUp,
  Wrench,
  X,
} from "lucide-react";
import { clearAuth, getStoredUser } from "@/api/client";
import {
  type MonitorItem,
  type ProductCopy,
  type RunPermissions,
  type RunInstance,
  type CacheMeta,
  type RunStep,
  type Vision,
  type WorkbenchItem,
  type BlockOutput,
  type BootstrapResponse,
  type CustomModuleDef,
  type CustomParamDef,
  type FeasibilityResult,
  type ModuleDef,
  type ModuleType,
  type Playbook,
  type PlaybookBlock,
  workbenchApi,
} from "@/api/workbench";

interface ChatItem {
  id: string;
  role: "user" | "assistant";
  text: string;
  image_count?: number;
}

const PLATFORM_LABELS: Record<string, string> = {
  all: "不限市场",
  auto: "自动锁定最高热平台",
  tmall: "天猫",
  jd: "京东",
  douyin: "抖音",
  xiaohongshu: "小红书",
  taobao: "淘宝",
};

const PARAM_LABELS: Record<string, string> = {
  keyword: "关键词",
  metric: "关注指标",
  platform: "市场范围",
  days: "观察天数",
  limit: "样本数量",
  data_source: "数据来源",
  top_k: "对比数量",
  focus: "分析侧重",
  price_tier: "价格定位",
  style_note: "设计偏好",
  metric_note: "口径说明",
  sku: "商品编号",
  store: "店铺",
  category: "类目",
  threshold_pct: "提醒阈值",
  margin_pct: "毛利率",
  interval_minutes: "间隔分钟数",
};

function ModuleIcon({ type }: { type: ModuleType }) {
  const cls = "h-4 w-4 text-[#5C5B56] shrink-0";
  if (type === "market_trend") return <BarChart2 className={cls} strokeWidth={1.6} />;
  if (type === "fetch" || type === "watch_monitor") return <Activity className={cls} strokeWidth={1.6} />;
  if (type === "product_list") return <Package className={cls} strokeWidth={1.6} />;
  if (type === "trend") return <TrendingUp className={cls} strokeWidth={1.6} />;
  if (type === "market_insight") return <Compass className={cls} strokeWidth={1.6} />;
  if (type === "compare") return <LayoutGrid className={cls} strokeWidth={1.6} />;
  if (type === "review") return <MessageSquare className={cls} strokeWidth={1.6} />;
  if (type === "product_design") return <Layers className={cls} strokeWidth={1.6} />;
  if (type === "custom") return <Wrench className={cls} strokeWidth={1.6} />;
  return <SlidersHorizontal className={cls} strokeWidth={1.6} />;
}

function Sparkline({
  points,
  accentColor = "#161614",
}: {
  points: Array<{ date: string; value: number | null }>;
  accentColor?: string;
}) {
  const valid = points.filter((p) => typeof p.value === "number") as Array<{
    date: string;
    value: number;
  }>;
  if (valid.length < 2) {
    return <div className="text-xs text-[#8A8882] py-2">暂无足够历史点位绘制走势</div>;
  }
  const values = valid.map((p) => p.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const width = 200;
  const height = 54;
  const padX = 4;
  const padY = 8;

  const coords = valid.map((p, idx) => {
    const x = padX + (idx / (valid.length - 1)) * (width - padX * 2);
    const y = padY + (1 - (p.value - min) / span) * (height - padY * 2);
    return { x, y };
  });
  const polyline = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const last = coords[coords.length - 1];

  return (
    <div className="shrink-0">
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <line x1="0" y1="12" x2={width} y2="12" stroke="#ECEAE4" strokeWidth="1" />
        <line x1="0" y1="28" x2={width} y2="28" stroke="#ECEAE4" strokeWidth="1" />
        <line x1="0" y1="44" x2={width} y2="44" stroke="#ECEAE4" strokeWidth="1" />
        <polyline
          fill="none"
          stroke={accentColor}
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={polyline}
        />
        <circle cx={last.x} cy={last.y} r="2.5" fill="#B83B2A" />
      </svg>
      <div className="flex justify-between text-[11px] font-mono tabular-nums text-[#8A8882] mt-1">
        <span>{valid[0].date}</span>
        <span>{valid[Math.floor(valid.length / 2)].date}</span>
        <span>{valid[valid.length - 1].date}</span>
      </div>
    </div>
  );
}

const visionLabels: Record<keyof Vision, string> = {
  silhouette: "版型轮廓", craft_details: "领型与工艺细节", fabric_guess: "面料质感推测",
  color_palette: "主配色方案", visual_pros_cons: "主图构图优缺点与借鉴点",
};

interface ItemActions {
  target: Playbook["target"];
  watches: BootstrapResponse["watches"];
  updateHistory: (watchId: number, history: MonitorItem["history"]) => void;
  openTasks: () => void;
  rememberWatch: (row: BootstrapResponse["watches"][number]) => void;
  busy: boolean;
  setBusy: (value: boolean) => void;
  update: (item: WorkbenchItem, patch: Partial<WorkbenchItem>) => void;
}

function visibleSource(value?: string) {
  return value?.replace("KlearData ", "");
}

function ProductPreview({ item }: { item: WorkbenchItem }) {
  const image = item.image_url || item.image || "";
  const preview = (/^https?:\/\//i.test(image) ? image : "");
  return preview ? (
    <a href={preview} target="_blank" rel="noopener noreferrer" className="block w-full max-w-sm">
      <img src={preview} referrerPolicy="no-referrer" alt={item.name} loading="lazy"
        className="max-h-60 w-full rounded border border-[#E6E4DD] bg-white object-contain" />
      <span className="mt-1 block underline">查看商品大图</span>
    </a>
  ) : null;
}

function cacheMeta({ from_cache, cache_updated_at, cache_age_label, cache_invalidated_reason }: CacheMeta) {
  return { from_cache, cache_updated_at, cache_age_label, cache_invalidated_reason };
}

function CacheNote({ meta, label = "" }: { meta?: CacheMeta; label?: string }) {
  if (!meta?.from_cache && !meta?.cache_invalidated_reason) return null;
  return <p className="border-l-2 border-[#0F5C43] pl-2 text-xs leading-[1.65] text-[#0F5C43]">
    {meta.cache_invalidated_reason || (label + "本地缓存 · 更新于 " + meta.cache_age_label + " · 本次 0 积分")}
  </p>;
}

function ReviewQuery({ item, actions }: { item: WorkbenchItem; actions: ItemActions }) {
  const [readingReviews, setReadingReviews] = React.useState(false);
  const [message, setMessage] = React.useState("");
  const official = Boolean(item.review_source || item.reviews?.length);
  if (!item.product_id || !["tmall", "taobao", "jd"].includes(item.platform)) return null;

  async function fetchReviews(force = false) {
    if (!item.product_id || actions.busy || readingReviews) return;
    setReadingReviews(true);
    actions.setBusy(true);
    setMessage("");
    try {
      const result = await workbenchApi.fetchItemReviews({
        platform: item.platform, product_id: item.product_id, title: item.name, force_refresh: force,
      });
      if (result.status === "done") {
        actions.update(item, {
          review_cache: cacheMeta(result), reviews: result.reviews, review_source: "KlearData 官方商品评论接口", review_credits: result.credits_used,
        });
      }
      setMessage(result.from_cache ? "" : result.message + (result.credits_used == null ? "" : "，本次消耗 " + result.credits_used + " 积分"));
    } catch {
      setMessage("评论查询结果未确认，请先核对积分记录");
    } finally {
      setReadingReviews(false);
      actions.setBusy(false);
    }
  }


  return <div className="space-y-1 py-2 text-xs leading-[1.65]">
    <CacheNote meta={item.review_cache} label="评论来自" />
    <button type="button" disabled={actions.busy || readingReviews} onClick={() => fetchReviews(official)}
      className="rounded border border-[#D5D2C9] bg-white px-3 py-2 text-[#161614] disabled:opacity-50">
      {readingReviews ? "正在查询评论……" : official ? "强制刷新评论" : "拉取官方评论"}
    </button>
    <p>实时查询每款约 48 积分</p>
    <p role="status">{message}</p>
  </div>;
}

function ProductRow({ item, actions }: { item: WorkbenchItem; actions: ItemActions }) {
  const detailCost = item.platform === "jd" ? "每款约 96 积分" : item.platform === "douyin"
    ? "按接口实际用量扣积分" : "每款约 24 积分";
  const pending = item.pending_task;
  const [link, setLink] = React.useState("");
  const [analyzing, setAnalyzing] = React.useState(false);
  const [visionError, setVisionError] = React.useState("");
  const [open, setOpen] = React.useState(false);
  const [loading, setLoading] = React.useState(false);
  const [message, setMessage] = React.useState("");
  const price = item.price;
  const image = item.image_url || item.image;
  const url = item.url;
  const watched = actions.watches.some(row => (url && row.url === url) ||
    (item.product_id && row.product_id === item.product_id && row.platform === item.platform));
  async function addWatch() {
    actions.setBusy(true);
    setMessage("");
    try {
      const payload = { name: item.name.slice(0, 180), platform: item.platform, url: url || "",
        product_id: item.product_id || "", product_type: actions.target.keyword?.trim().slice(0, 120) || "未分类" };
      const result = await workbenchApi.addWatch(payload);
      actions.rememberWatch({ ...payload, id: result.watch_id, active: true });
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "加入监控失败，请稍后重试");
    } finally {
      actions.setBusy(false);
    }
  }
  const monthly = item.monthly_sales;
  const volume = item.sales_volume;
  const priceText = price == null ? "未标价" : "¥" + price.toFixed(2);

  async function analyze() {
    if (analyzing) return;
    actions.setBusy(true);
    setAnalyzing(true);
    setVisionError("");
    try {
      const res = await workbenchApi.visionAnalyze(item.name, image || link.trim(), item.platform, price, item.product_id);
      if (res.data) actions.update(item, { vision: res.data, vision_cache: cacheMeta(res), vision_message: undefined });
      else setVisionError(res.message || "暂未取得识图结果");
    } catch {
      setVisionError("识图失败，请稍后重试");
    } finally {
      setAnalyzing(false);
      actions.setBusy(false);
    }
  }

  async function refresh(force = false) {
    if (loading || actions.busy) return;
    actions.setBusy(true);
    setLoading(true);
    setMessage("");
    try {
      const result = await workbenchApi.fetchItemDetail({
        platform: item.platform, product_id: item.product_id, name: item.name,
        url: item.url, pending_task: pending,
        force_refresh: force, list_title: item.list_title ?? item.name,
        list_price: "list_price" in item ? item.list_price : item.detail_source ? null : item.price,
        prefer_official: true,
      });
      if (result.status === "done" && result.data) {
        const values = Object.entries(result.data).filter(([key, value]) =>
          value != null && value !== "" && (key !== "reviews" || result.data?.reviews?.length));
        actions.update(item, {
          ...Object.fromEntries(values), ...cacheMeta(result),
          list_title: item.list_title ?? item.name,
          list_price: "list_price" in item ? item.list_price : item.detail_source ? null : item.price,
          pending_task: undefined,
          detail_message: undefined,
          ...(result.data.image_url && result.data.image_url !== image ? { vision: undefined, vision_cache: undefined, vision_message: undefined } : {}),
        });
        setMessage(result.from_cache ? "" : "已更新实时返回的字段，其余信息保留原值");
      } else {
        actions.update(item, {
          pending_task: result.pending_task,
          detail_message: result.message,
        });
        setMessage(result.message || "暂未取到详情");
      }
    } catch {
      setMessage("查询失败，请检查商品编号或稍后重试");
    } finally {
      setLoading(false);
      actions.setBusy(false);
    }
  }

  return (
    <div className="border-b last:border-0 border-[#E6E4DD] text-[13px] tabular-nums">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-3 py-2.5 text-left hover:bg-[#F8F7F4]">
        <span className="min-w-0 flex-1 break-words font-medium">{item.name}</span>
        <span className="whitespace-nowrap">{priceText}</span>
        <span className="text-xs text-[#5C5B56]">{PLATFORM_LABELS[item.platform] || "其他平台"}</span>
        <span className="text-xs whitespace-nowrap">{open ? "收起" : "展开"}</span>
      </button>
      {open && (
        <div className="flex flex-wrap gap-3 bg-[#F8F7F4] p-3 text-xs leading-relaxed text-[#5C5B56]">
          <ProductPreview item={item} />
          <div className="min-w-0 flex-1 basis-40 space-y-1 break-words">
            {item.detail_source && <p className="text-[#0F5C43]">来自{item.detail_source}</p>}
            <p>价格 {priceText}</p>
            {item.sales_text && <p>{item.sales_text}</p>}
            <p>月销量 {monthly == null ? "暂无数据" : monthly.toLocaleString() + " 件"}</p>
            {monthly == null && volume != null && <p>销量 {volume.toLocaleString()} 件（周期未注明）</p>}
            <p>店铺 {item.shop_name || "暂无数据"}</p>
            <p>促销 {item.promo || "暂无数据"}</p>
            {url && <a href={url} target="_blank" rel="noopener noreferrer"
              className="inline-block text-[#0F5C43] underline">查看原商品链接</a>}
            <button type="button" disabled={actions.busy || loading || (!item.product_id && !url)} onClick={() => refresh()}
              className="block rounded bg-[#161614] px-3 py-2 text-white disabled:opacity-50">
              {loading ? "正在查询……" : pending ? "继续查询" : "拉取官方详情（含主图）"}
            </button>
            <button type="button" disabled={actions.busy || watched || (!item.product_id && !url)}
              onClick={addWatch} className="block py-1 text-[#0F5C43] disabled:text-[#5C5B56]">
              {watched ? "已加入监控" : "加入监控"}
            </button>
            <CacheNote meta={item} />
            {!pending && <div className="flex flex-wrap items-center gap-2 py-1">
              <button type="button" disabled={actions.busy || loading || (!item.product_id && !url)}
                onClick={() => refresh(true)} className="py-1 text-[#161614] underline disabled:opacity-50">
                强制刷新
              </button>
              <span>实时更新可能消耗积分，{detailCost}</span>
            </div>}
            <ReviewQuery item={item} actions={actions} />
            <p role="status">{message || item.detail_message || (!item.product_id && !url ? "缺少商品编号和链接" : "")}</p>
          </div>
          <div className="basis-full space-y-2 border-t border-[#E6E4DD] pt-3">
            {!!item.reviews?.length && <section className="space-y-1 break-words pb-2">
              <h4 className="font-medium text-[#161614]">买家评价摘录</h4>
              {item.review_source && <p>来自官方评论接口，重跑「买家评价与痛点提取」即可引用。</p>}
              {item.reviews.map((review, i) => <blockquote key={i}>{review}</blockquote>)}
            </section>}
            {!image && <input type="url" aria-label="商品图片链接" placeholder="粘贴商品图片链接"
              className="w-full rounded border border-[#E6E4DD] bg-white p-2"
              value={link} disabled={analyzing} onChange={e => setLink(e.target.value)} />}
            <button type="button" disabled={actions.busy || analyzing || loading || !(image || link.trim())} onClick={analyze}
              className="rounded border border-[#D5D2C9] bg-white px-3 py-2 text-[#161614] disabled:opacity-50">
              {analyzing ? "正在识图……" : "识图分析"}
            </button>
            <CacheNote meta={item.vision_cache} label="识图来自" />
            <p role="status">{visionError || visibleSource(item.vision_message) || "自动识别商品主图的版型、工艺与配色"}</p>
            {item.vision && <dl className="space-y-2 rounded bg-white p-3">
              {(Object.keys(visionLabels) as (keyof Vision)[]).map(key => (
                <div key={key}>
                  <dt className="font-medium text-[#161614]">{visionLabels[key]}</dt>
                  <dd>{item.vision?.[key]}</dd>
                </div>
              ))}
            </dl>}
            {item.vision && <p>已加入商品分析。重跑后续新品设计模块即可引用。</p>}
          </div>
        </div>
      )}
    </div>
  );
}

const smallAction = "rounded border border-[#D5D2C9] px-3 py-1.5 text-xs hover:bg-[#F8F7F4] disabled:opacity-50";

function WatchHistory({ item, actions }: { item: MonitorItem; actions: ItemActions }) {
  return (
    <WatchMonitorItemCard
      item={item}
      busy={actions.busy}
      setBusy={actions.setBusy}
      onUpdateHistory={actions.updateHistory}
    />
  );
}

function CopyPanel({ data, actions }: { data: Record<string, unknown>; actions: ItemActions }) {
  const [draft, setDraft] = React.useState<ProductCopy>();
  const [notice, setNotice] = React.useState("");
  const product = String(data.product_concept || actions.target.keyword || "");
  async function generate() {
    actions.setBusy(true);
    setNotice("正在生成文案…");
    try {
      setDraft(await workbenchApi.generateCopy({
        product_name: product, platform: actions.target.platform || "通用",
        highlights: [data.design_elements, ...(Array.isArray(data.differentiators) ? data.differentiators : [])]
          .filter(Boolean).map(String),
        target_audience: String(data.target_audience || ""), tone: "简洁自然，只写有依据的卖点",
      }));
      setNotice("");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "文案生成失败，请稍后重试");
    } finally {
      actions.setBusy(false);
    }
  }
  async function copy() {
    if (!draft) return;
    try {
      await navigator.clipboard.writeText([draft.title, ...draft.bullets, draft.description].join("\n"));
      setNotice("已复制");
    } catch {
      setNotice("复制失败，请选中文案后手动复制。");
    }
  }
  return <div className="space-y-3 border-t border-[#E6E4DD] pt-3 text-[13px] leading-relaxed">
    <button type="button" className={smallAction} disabled={!product || actions.busy} onClick={generate}>一键生成商品文案</button>
    {draft && <div className="space-y-2 whitespace-pre-wrap break-words">
      <h4 className="font-medium">商品标题</h4><p>{draft.title}</p>
      <h4 className="font-medium">核心卖点</h4><ul>{draft.bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>
      <h4 className="font-medium">详情文案</h4><p>{draft.description}</p>
      <button type="button" className={smallAction} onClick={copy}>一键复制</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}

function AdviceTask({ title, summary, target, stores, openTasks }: {
  openTasks: () => void; title: string; summary: string; target: Playbook["target"]; stores: BootstrapResponse["stores"];
}) {
  const [store, setStore] = React.useState(target.store || (stores.length === 1 ? stores[0].store : ""));
  const current = stores.find(row => row.store === store);
  const [selected, setSelected] = React.useState(target.sku && (target.store || current?.skus.includes(target.sku)) ? target.sku : "");
  const sku = selected || (current?.skus.length === 1 ? current.skus[0] : "");
  const [state, setState] = React.useState<"idle" | "saving" | "done">("idle");
  const [error, setError] = React.useState("");

  async function submit() {
    setError("");
    setState("saving");
    try {
      await workbenchApi.createTask({ title, summary, store, sku, platform: current?.platform || "", action_type: "advice" });
      setState("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "转入失败，请稍后重试");
      setState("idle");
    }
  }

  if (state === "done") return <p role="status" className="pt-2 text-xs text-[#0F5C43]">
    已转入经营任务<button type="button" className="ml-3 underline underline-offset-4" onClick={openTasks}>查看经营任务</button>
  </p>;
  return <fieldset disabled={state === "saving"} className="space-y-2 pt-2 text-xs text-[#5C5B56]">
    <p>转入后等待审批，按店铺和商品复查 7 天经营与广告数据。</p>
    <div className="flex flex-wrap items-center gap-2">
      {target.store ? <span>{store}</span> :
        <select aria-label="任务店铺" value={store} className="max-w-full bg-transparent py-1"
          onChange={e => { setStore(e.target.value); setSelected(""); setError(""); }}>
          <option value="">选择店铺</option>
          {stores.map(row => <option key={row.store}>{row.store}</option>)}
        </select>}
      {target.sku && target.store ? <span>{sku}</span> :
        <select aria-label="任务商品" value={sku} className="max-w-full bg-transparent py-1"
          onChange={e => { setSelected(e.target.value); setError(""); }}>
          <option value="">选择商品</option>
          {current?.skus.map(id => <option key={id}>{id}</option>)}
        </select>}
      <button type="button" disabled={!store || !sku || !title} onClick={submit}
        className="rounded border border-[#D5D2C9] px-3 py-1.5 hover:bg-[#F2F0EB] disabled:opacity-50">
        {state === "saving" ? "正在转入…" : "转为经营任务"}
      </button>
    </div>
    {!store && !stores.length && <p>请先在数据源与设置中导入店铺经营数据。</p>}
    {error && <p role="alert" className="text-[#B83B2A]">{error}</p>}
  </fieldset>;
}


function normalizeMetric(value: unknown): Metric {
  const name = String(value).trim().toLowerCase();
  if (["销售额", "月销售额", "gmv"].includes(name)) return "月销售额";
  if (["价格", "均价", "平均成交价", "asp"].includes(name)) return "平均成交价";
  return "月销量";
}

function rankMarkets(output: BlockOutput, metric: Metric): BlockOutput {
  const data = output.data;
  if (!Array.isArray(data?.markets)) return output;
  const rows = data.markets.map(row => ({
    ...row,
    units: "units" in row ? row.units : row.monthly_sales,
    asp: "asp" in row ? row.asp : row.status?.includes("样本") ? null : row.avg_price,
  }));
  const candidates = {
    "月销量": ["units", "sample_sales", "sample_count"],
    "月销售额": ["gmv"],
    "平均成交价": ["asp", "avg_price"],
  }[metric];
  const key = candidates.find(k => rows.some(row => row[k] != null)) ?? candidates[candidates.length - 1];
  const labels: Record<string, string> = { sample_sales: "样本销量", sample_count: "样本数", avg_price: "样本均价" };
  const basis = labels[key] ?? metric;
  const markets = rows.map(row => ({
    ...row, monthly_sales: row.units, avg_price: row.asp ?? row.avg_price,
    indicator: basis, heat_score: row[key] ?? 0,
  })).sort((a, b) => Number(b[key] != null) - Number(a[key] != null) || b.heat_score - a.heat_score);
  const max = markets[0]?.heat_score;
  const top = max > 0 && markets[1]?.heat_score !== max ? markets[0] : undefined;
  for (const row of markets) row.progress = max > 0 ? Math.round(row.heat_score * 100 / max) : 0;
  return { ...output, meta: output.meta?.replace(/\S+$/, metric),
    source_detail: { ...output.source_detail, "查询指标": metric, "热度依据": basis },
    data: { ...data, markets, metric, top_platform: top?.platform ?? null,
      top_platform_label: top?.platform_label ?? "暂无领先平台",
      proxy_note: `按${basis}排名。切换指标不消耗积分。` } };
}

function OutputBody({ viewingInstance, onMetric, output, block, actions, stores, hasOfficialReviews }: {
  viewingInstance?: RunInstance;
  onMetric: (value: Metric) => void;
  stores: BootstrapResponse["stores"]; hasOfficialReviews: boolean;
  output?: BlockOutput; block: PlaybookBlock; actions: ItemActions;
}) {
  const [showSource, setShowSource] = React.useState(false);

  if (!output || output.status === "idle") {
    return (
      <div className="mt-4 pt-3 border-t border-[#E6E4DD] text-xs text-[#8A8882]">
        点击上方「运行方案」或右侧「重跑」拉取最新结果
      </div>
    );
  }
  if (output.status === "waiting") {
    return <p className="mt-4 text-xs text-[#5C5B56]">等待前序模块完成</p>;
  }


  if (output.status === "running") {
    return (
      <div className="mt-4 pt-3 border-t border-[#E6E4DD] text-xs text-[#5C5B56]">
        {output.message || "正在准备「" + block.title + "」……"}
        <WorkbenchSkeleton type={output.card_type ?? block.type} />
      </div>
    );
  }

  if (output.status === "error") {
    return (
      <div className="mt-4 pt-3 border-t border-[#E6E4DD] text-xs text-[#B83B2A]">
        执行受阻：{output.error || "服务暂未返回有效结果"}
      </div>
    );
  }

  const data = (output.data || {}) as Record<string, unknown>;
  const cardType = output.card_type;

  return (
    <div className="mt-4 pt-4 border-t border-[#E6E4DD]">
      {/* 1. 跨市场热度与搜索量 */}
      {cardType === "market_trend" && <MarketTrendCard blockId={block.id} isArchive={Boolean(viewingInstance)} data={data} busy={actions.busy} onMetric={onMetric} />}

      {/* 2. AI 市场解析与评价 */}
      {cardType === "insight_card" && (
        <div className="space-y-2.5">
          <div className="text-sm font-semibold leading-snug text-[#161614]">
            {String(data.headline || "")}
          </div>
          <ul className="space-y-1.5 text-[13px] leading-relaxed text-[#5C5B56] list-disc pl-4">
            {((data.points as string[]) || []).map((pt, i) => (
              <li key={i}>{pt}</li>
            ))}
          </ul>
        </div>
      )}

      {/* 3. 单品监控与变动报告 */}
      {cardType === "watch_monitor" && (
        Array.isArray(data.items) && data.items.length
          ? (data.items as MonitorItem[]).map(item => <WatchHistory key={item.watch_id} item={item} actions={actions} />)
          : <p className="text-[13px] text-[#5C5B56]">
              {typeof data.note === "string" && data.note
                ? data.note
                : "未匹配到监控清单中的商品，请展开上方「参数」填写已监控的商品关键词后重跑。"}
            </p>
      )}
      {cardType === "product_list" && (
        <div>
          {Array.isArray(data.items) && data.items.length > 0 ? (
            (data.items as WorkbenchItem[]).map((item, i) => data.store_ranking === true ? (
              <div key={i} className="border-b border-[#E6E4DD] py-3 text-[13px] leading-[1.65] last:border-0">
                <div className="flex items-baseline gap-2 font-medium">
                  <span className="tabular-nums text-[#8A8882]">{i + 1}</span>
                  <span className="min-w-0 break-words">{item.name}</span>
                </div>
                <p className="text-[#5C5B56]">{item.platform_label}　{item.shop_name}</p>
                <div className="mt-1 flex flex-wrap gap-x-4 tabular-nums">
                  <span>销量 {item.sales_volume ?? "暂无数据"}</span>
                  <span>销售额 {item.sales == null ? "暂无数据" : "¥" + item.sales.toFixed(2)}</span>
                  <span>均价 {item.price == null ? "暂无数据" : "¥" + item.price.toFixed(2)}</span>
                </div>
              </div>
            ) : (
              <ProductRow key={item.platform + "-" + (item.product_id || item.name) + "-" + i} item={item} actions={actions} />
            ))
          ) : (
            <div className="text-xs text-[#8A8882]">
              {data.store_ranking === true ? "当前范围暂无商品，请检查店铺、平台和已导入的经营日报。" : "暂无对应商品，请确认数据源已连接，勾选联网实时抓取后重跑。"}
            </div>
          )}
        </div>
      )}

      {/* 4. 新品设计与开发方案 */}
      {cardType === "design_card" && (
        <div className="space-y-4">
          <div className="text-sm font-semibold leading-snug text-[#161614]">
            {String(data.product_concept || "")}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[13px]">
            <div className="p-3 rounded-md bg-[#F8F7F4] border border-[#E6E4DD]">
              <div className="text-xs text-[#8A8882] mb-1">目标人群与场景</div>
              <div className="text-[#161614] leading-relaxed">
                {String(data.target_audience || "")}
              </div>
              <div className="text-xs text-[#5C5B56] mt-1">{String(data.usage_scene || "")}</div>
            </div>
            <div className="p-3 rounded-md bg-[#F8F7F4] border border-[#E6E4DD]">
              <div className="text-xs text-[#8A8882] mb-1">定价与毛利思路</div>
              <div className="text-[#161614] leading-relaxed">
                {String(data.price_suggestion || "")}
              </div>
            </div>
            <div className="p-3 rounded-md bg-[#F8F7F4] border border-[#E6E4DD] sm:col-span-2">
              <div className="text-xs text-[#8A8882] mb-1">版型、面料与配色要素</div>
              <div className="text-[#161614] leading-relaxed">
                {String(data.design_elements || "")}
              </div>
            </div>
          </div>
          {Array.isArray(data.differentiators) && data.differentiators.length > 0 && (
            <div className="space-y-1">
              <div className="text-xs font-medium text-[#8A8882]">核心差异化卖点</div>
              <ul className="list-disc pl-4 space-y-1 text-[13px] text-[#5C5B56]">
                {(data.differentiators as string[]).map((d, i) => (
                  <li key={i}>{d}</li>
                ))}
              </ul>
            </div>
          )}
          {typeof data.sampling_checklist === "string" && (
            <div className="text-xs text-[#5C5B56] pt-2 border-t border-[#E6E4DD]">
              打样验收：{data.sampling_checklist}
            </div>
          )}
          <CopyPanel data={data} actions={actions} />
        </div>
      )}

      {/* 5. 自定义模块输出 */}
      {cardType === "custom_card" && (
        <div className="space-y-2">
          <div className="text-sm font-semibold leading-snug text-[#161614]">
            {String(data.headline || "")}
          </div>
          <p className="text-[13px] leading-relaxed text-[#5C5B56] whitespace-pre-line">
            {String(data.body || "")}
          </p>
        </div>
      )}

      {/* 6. 实时商品动向 */}
      {cardType === "price_trend" && (
        <div className="space-y-3">
          {typeof data.data_source_label === "string" && data.data_source_label && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span
                className={`inline-flex items-center rounded border px-2 py-0.5 font-medium ${
                  data.data_source_type === "watch"
                    ? "border-[#B8DACB] bg-[#EBF4F0] text-[#0F5C43]"
                    : data.data_source_type === "store"
                      ? "border-[#DFD8C8] bg-[#F5F2EA] text-[#6B5A3E]"
                      : data.data_source_type === "ambiguous"
                        ? "border-[#F0D7A7] bg-[#FDF6E7] text-[#8C5A00]"
                        : "border-[#E6E4DD] bg-[#F8F7F4] text-[#8A8882]"
                }`}
              >
                当前来源：{data.data_source_label}
              </span>
            </div>
          )}
          {data.needs_source_choice === true ? (
            <div className="rounded-md border border-[#F0D7A7] bg-[#FDF6E7] px-3.5 py-3 text-xs leading-relaxed text-[#6E4700]">
              {typeof data.fallback_note === "string" && data.fallback_note
                ? data.fallback_note
                : "本地同时存在竞品监控快照与店铺经营数据，请在左侧 AI 对话中选择要使用的数据源。"}
            </div>
          ) : (
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
              <div className="space-y-1.5">
                {typeof data.price === "number" ? (
                  <div className="flex items-baseline gap-2.5">
                    <span className="font-mono tabular-nums text-[28px] font-semibold tracking-tight leading-snug text-[#161614]">
                      ¥{data.price.toFixed(2)}
                    </span>
                    {typeof data.delta_pct === "number" && (
                      <span
                        className={`font-mono tabular-nums text-xs font-medium px-2 py-0.5 rounded ${
                          data.delta_pct < 0
                            ? "bg-[#FBECE9] text-[#B83B2A]"
                            : "bg-[#EBF4F0] text-[#0F5C43]"
                        }`}
                      >
                        {data.delta_pct > 0 ? `+${data.delta_pct}%` : `${data.delta_pct}%`}
                      </span>
                    )}
                  </div>
                ) : (
                  <div className="text-sm font-medium text-[#161614]">暂无价格记录</div>
                )}
                {typeof data.fallback_note === "string" && data.fallback_note && (
                  <div className="text-xs text-[#5C5B56]">{data.fallback_note}</div>
                )}
              </div>
              <Sparkline
                points={
                  Array.isArray(data.series)
                    ? (data.series as Array<{ date: string; value: number | null }>)
                    : []
                }
              />
            </div>
          )}
        </div>
      )}

      {/* 7. 店内销量与转化走势 */}
      {cardType === "store_trend" && (
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div className="grid grid-cols-3 gap-4">
            <div>
              <div className="text-xs text-[#8A8882]">累计订单</div>
              <div className="font-mono tabular-nums text-xl font-semibold leading-snug text-[#161614] mt-0.5">
                <WorkbenchNumber animate={!viewingInstance} value={typeof data.total_orders === "number" ? data.total_orders : null} />
              </div>
            </div>
            <div>
              <div className="text-xs text-[#8A8882]">累计销售额</div>
              <div className="font-mono tabular-nums text-xl font-semibold leading-snug text-[#161614] mt-0.5">
                <WorkbenchNumber animate={!viewingInstance} value={typeof data.total_sales === "number" ? data.total_sales : null} prefix="¥" />
              </div>
            </div>
            <div>
              <div className="text-xs text-[#8A8882]">平均转化率</div>
              <div className="font-mono tabular-nums text-xl font-semibold leading-snug text-[#161614] mt-0.5">
                <WorkbenchNumber animate={!viewingInstance} value={typeof data.avg_cvr === "number" ? data.avg_cvr : null} suffix="%" />
              </div>
            </div>
          </div>
          <Sparkline
            points={
              Array.isArray(data.series)
                ? (data.series as Array<{ date: string; value: number | null }>)
                : []
            }
            accentColor="#0F5C43"
          />
        </div>
      )}

      {/* 8. 竞品横向对比 */}
      {cardType === "compare_table" && (
        <div>
          {Array.isArray(data.rows) && data.rows.length > 0 ? (
            <CompareItemList
              rows={data.rows as CompareRowItem[]}
              keyword={String(data.keyword || block.params?.keyword || actions.target.keyword || "")}
              watches={actions.watches}
              busy={actions.busy}
              onRememberWatch={actions.rememberWatch}
            />
          ) : (
            <div className="text-xs text-[#8A8882]">
              暂无同品类关注商品，你可以补充关键词或开启外部行情联网抓取自动补齐竞品样本。
            </div>
          )}
        </div>
      )}

      {/* 9. 差评与消费者偏好 */}
      {cardType === "review_card" && (
        <div className="space-y-1.5">
          <div className="text-sm font-semibold leading-snug text-[#161614]">
            {String(data.headline || "暂无评价摘要")}
          </div>
          <p className="text-[13px] leading-relaxed text-[#5C5B56]">
            {String(data.suggestion || "")}
          </p>
          {Array.isArray(data.items) && (data.items as WorkbenchItem[]).map((item, i) => (
            <section key={i} className="border-t border-[#E6E4DD] pt-2 text-[13px] leading-[1.65]">
              <h4 className="font-medium">{item.name || "商品 " + (i + 1)}</h4>
              <ReviewQuery item={item} actions={actions} />
              <details>
                <summary className="cursor-pointer">查看评价原文（{item.reviews?.length} 条）</summary>
                {item.reviews?.map((text, index) => <blockquote key={index}>{text}</blockquote>)}
              </details>
              <p className="text-xs text-[#5C5B56]">刷新原文后，重跑评价模块更新摘要。</p>
            </section>
          ))}
          {data.inferred === true && hasOfficialReviews && (
            <p className="pt-2 text-xs leading-relaxed text-[#0F5C43]">
              前序热销列表已拉取真实官方评论，点右上角「重跑」即可按真实买家评价更新。
            </p>
          )}
        </div>
      )}

      {/* 10. 应对建议 */}
      {cardType === "advice_card" && (
        <div className="space-y-1.5">
          <div className="text-sm font-semibold leading-snug text-[#161614]">
            {String(data.headline || "暂无建议")}
          </div>
          <p className="text-[13px] leading-relaxed text-[#5C5B56]">
            {String(data.detail || "")}
          </p>
          <AdviceTask key={JSON.stringify([actions.target, data.headline, data.detail])}
            title={String(data.headline || "")} summary={String(data.detail || "")}
            target={actions.target} stores={stores} openTasks={actions.openTasks} />
        </div>
      )}

      {output.source_detail && (
        <div className="mt-3 pt-2 flex items-center justify-between text-xs">
          <button
            type="button"
            onClick={() => setShowSource((prev) => !prev)}
            className="text-[#8A8882] hover:text-[#161614] cursor-pointer transition-colors"
          >
            {showSource ? "收起来源详情" : "查看来源详情"}
          </button>
        </div>
      )}
      {showSource && output.source_detail && (
        <div className="mt-2 p-3 rounded bg-[#F8F7F4] border border-[#E6E4DD] text-xs font-mono text-[#5C5B56] space-y-1">
          {Object.entries(output.source_detail).map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4">
              <span className="text-[#8A8882]">{k}</span>
              <span className="min-w-0 break-words text-right">{String(v).replace("KlearData ", "")}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

type DropSlot = { stage: number; index: number };
type CardDrag = {
  pointer: number;
  block: PlaybookBlock;
  box: DOMRect;
  offsetX: number;
  offsetY: number;
  slot: DropSlot | null;
};

const stageLabel = (stage: number) => String(stage).padStart(2, "0");

// 测量网格外框，内部卡片的让位动画不会改变命中范围。
function locateSlot(rail: HTMLElement, x: number, y: number): DropSlot | null {
  for (const zone of Array.from(rail.querySelectorAll<HTMLElement>("[data-stage]"))) {
    const bounds = zone.getBoundingClientRect();
    if (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom) continue;
    const stage = Number(zone.dataset.stage);
    if (zone.hasAttribute("data-insert")) return { stage, index: 0 };
    const cells = Array.from(zone.querySelectorAll<HTMLElement>("[data-cell]"));
    const gap = cells.findIndex(cell => cell.dataset.cell === "gap");
    let nearest = 0;
    let distance = Infinity;
    let after = false;
    cells.forEach((cell, i) => {
      const rect = cell.getBoundingClientRect();
      const dx = Math.max(rect.left - x, 0, x - rect.right);
      const dy = Math.max(rect.top - y, 0, y - rect.bottom);
      if (dx * dx + dy * dy >= distance) return;
      distance = dx * dx + dy * dy;
      nearest = i;
      after = rect.width < bounds.width * 0.75
        ? x > rect.left + rect.width / 2
        : y > rect.top + rect.height / 2;
    });
    // 已有占位时直接交换网格位置，防止指针静止时落点来回跳动。
    return { stage, index: gap >= 0 ? nearest : nearest + Number(after) };
  }
  return null;
}

const sources: ModuleType[] = ["market_trend", "product_list", "fetch", "trend", "watch_monitor"];

function standardBlock(def: ModuleDef, stage: number): PlaybookBlock {
  return {
    id: `b_${def.type}_${Date.now()}`,
    type: def.type,
    stage,
    title: def.title,
    params: { ...def.default_params },
    needs_approval: def.needs_approval,
  };
}

function compositionIssues(blocks: PlaybookBlock[], modules: ModuleDef[]) {
  return blocks.flatMap(block => {
    const consumer = modules.find(m => m.type === block.type);
    if (!consumer?.requires_any?.length) return [];
    const providers = modules.filter(m => m.produces.some(key => consumer.requires_any.includes(key)));
    const candidates = blocks.filter(b => providers.some(m => m.type === b.type));
    if (candidates.some(b => b.stage < block.stage)) return [];
    const existing = candidates[0];
    const provider = existing ? providers.find(m => m.type === existing.type) : providers[0];
    if (!provider) return [];
    const name = "「" + provider.title + "」";
    const title = "「" + consumer.title + "」";
    return [{
      block, provider, existing,
      code: existing ? "wrong_stage_order" : "missing_prerequisite",
      message: existing ? "请把" + name + "移到" + title + "之前的阶段。"
        : title + "缺少前置数据，建议在前面的阶段加入" + name + "。",
    }];
  });
}

function compactStages(blocks: PlaybookBlock[]) {
  const stages = [...new Set(blocks.map(b => b.stage))].sort((a, b) => a - b);
  return blocks.map(b => ({ ...b, stage: stages.indexOf(b.stage) + 1 }))
    .sort((a, b) => a.stage - b.stage);
}

const blockStaggerMs = 45;

function newPlan(): Playbook {
  return ordered({
    blocks: [], schedule: { enabled: false, interval_minutes: 1440, threshold_pct: 10 },
    id: crypto.randomUUID(), is_new: true, name: "新方案",
    chat_history: [], last_outputs: {}, target: { keyword: "", platform: "all", metric: "月销量" },
  });
}

const exampleRequest = "帮我分析法式连衣裙在各平台的市场热度与热销商品，并给出新品开发建议";

function exampleDraft(plan: Playbook, registry: ModuleDef[], userMsg: ChatItem): PlanDraftState {
  const target = { keyword: "法式连衣裙", platform: "all", metric: "月销量" };
  const modules = [
    ["market_trend", "跨市场热度与搜索量"], ["product_list", "热销商品列表分析"],
    ["market_insight", "市场解析与评价"], ["product_design", "新品设计与开发方案"],
  ] as const;
  const blocks = modules.map(([type, title], index) => {
    const def = registry.find(module => module.type === type);
    return {
      id: crypto.randomUUID(), type, title, stage: index < 2 ? 1 : 2,
      params: { ...def?.default_params }, needs_approval: def?.needs_approval ?? index < 2,
    };
  });
  const messageId = crypto.randomUUID();
  const intro = userMsg.image_count
    ? "已识别到你截图中的「法式复古高腰连衣裙」（¥159–189、抖音与天猫热销）。"
    : "我们用法式连衣裙来练习。";
  return {
    messageId, status: "pending", needsApproval: true,
    playbook: { ...plan, target, blocks, chat_history: [
      userMsg,
      { id: messageId, role: "assistant", text: intro + "先并行查看各平台热度和热销款，再结合月销量分析市场、整理新品开发建议。你可以先核对下面的两阶段草案。" },
    ] },
  };
}

function emptyWorkspace(): Playbook {
  return { id: "", name: "", blocks: [], target: {}, is_new: false,
    schedule: { enabled: false, interval_minutes: 1440 } };
}

function ordered(plan: Playbook): Playbook {
  const permissions = plan.permissions && { ...plan.permissions, use_knowledge_base: false };
  return { ...plan, permissions, blocks: compactStages(plan.blocks) };
}

const localOnly: RunPermissions = {
  allow_paid_detail: false, allow_paid_reviews: false, use_knowledge_base: false,
  allow_live_mcp: false, allow_vision: false,
};

function missingSearch(plan: Playbook) {
  const kinds = new Set(plan.blocks.map(b => b.type));
  const hasKeywordRequired = ["market_trend", "fetch", "watch_monitor", "compare"].some(t => kinds.has(t as ModuleType));
  const storeOnly = !hasKeywordRequired && (Boolean(plan.target.store) || kinds.has("trend"));
  return plan.blocks.filter(b => (["market_trend", "fetch", "watch_monitor", "compare"].includes(b.type) ||
    (!storeOnly && ["product_list", "review"].includes(b.type))) &&
    !plan.target.keyword?.trim() && !String(b.params?.keyword ?? "").trim());
}

function isWholeStore(plan: Playbook) {
  return !plan.target.keyword?.trim() && !plan.target.sku?.trim() && !missingSearch(plan).length &&
    !plan.blocks.some(b => ["market_trend", "fetch", "watch_monitor", "compare", "product_list", "review"].includes(b.type) && String(b.params?.keyword ?? "").trim());
}

function hasExternalBlocks(plan: Playbook) {
  return plan.blocks.some(b => ["market_trend", "compare", "product_list"].includes(b.type));
}

function highlight(node: HTMLElement | null) {
  if (!node) return;
  node.scrollIntoView({ block: "center" });
  node.focus({ preventScroll: true });
  node.animate?.([{ borderColor: "#B83B2A" }, { borderColor: "#D5D2C9" }], 1100);
}

type PermissionKey = "allow_live_mcp" | "allow_paid_detail" | "allow_paid_reviews" | "allow_vision";

function costEstimate(platform: string | undefined, permissions: RunPermissions) {
  const count = permissions.paid_item_limit ?? 2;
  const detail = permissions.allow_paid_detail;
  const reviews = permissions.allow_paid_reviews && platform !== "douyin" ? 48 : 0;
  const known = ["tmall", "taobao", "jd"].includes(platform || "");
  const price = reviews + (detail ? platform === "jd" ? 96 : 24 : 0);
  if (platform === "douyin") return (detail ? "抖音详情按实际用量计费。" : "") + "抖音暂不支持官方评论。";
  if (!known && detail) return "按所选数量，淘宝、天猫约 " + price * count +
    " 积分，京东约 " + (reviews + 96) * count + " 积分。抖音详情按实际用量计费。";
  return "预计最多查询 " + count + " 款，合计约 " + price * count + " 积分。";
}

const permissionLabels: Record<PermissionKey, { title: string; note: string }> = {
  allow_live_mcp: { title: "联网检索行情与热销商品", note: "含公开讨论，检索会消耗采集额度。" },
  allow_paid_detail: { title: "优先查询官方实时详情", note: "获取价格与高清主图。每款淘宝、天猫约 24 积分，京东约 96 积分，抖音按实际用量计费。" },
  allow_paid_reviews: { title: "查询官方买家评论", note: "每款约 48 积分。" },
  allow_vision: { title: "自动识别商品主图", note: "主图会发送给模型，可能消耗额度。" },
};

interface PlanRun {
  running: boolean;
  retryId?: string;
  steps: RunStep[];
  expanded: boolean;
  interrupted: boolean;
  stopped?: boolean;
  // 以模块编号记录等待状态、当前工具文案和已完成的结果。
  progress: Record<string, BlockOutput>;
}

const idleRun: PlanRun = { running: false, steps: [], expanded: false, interrupted: false, progress: {} };

type Confirmation = PlanGateState;

const toolTabs = ["监控清单", "经营任务", "文案历史"] as const;
type ToolTab = typeof toolTabs[number];
const taskLabels: Record<TaskSummary["status"], string> = {
  waiting_scope: "待选择范围", waiting_approval: "待审批", blocked: "需人工处理", paused: "已暂停",
  ready: "等待执行", running: "正在执行", waiting_review: "等待复查", completed: "复查完成",
  denied: "已拒绝", cancelled: "已取消",
};

function SnapshotSummary({ id }: { id: number }) {
  const [summary, setSummary] = React.useState("正在读取快照…");
  React.useEffect(() => {
    const controller = new AbortController();
    workbenchApi.watchHistory(id, controller.signal).then(({ history }) => {
      if (controller.signal.aborted) return;
      const price = history[0]?.fields.price;
      const count = (history.length === 100 ? "至少 " : "") + history.length + " 条快照";
      setSummary((price == null ? "暂无价格" : "最新价 ¥" + price) + "，" + count);
    }).catch(() => {
      if (!controller.signal.aborted) setSummary("快照暂时无法读取");
    });
    return () => controller.abort();
  }, [id]);
  return <span className="tabular-nums">{summary}</span>;
}

interface ToolboxProps {
  initial: ToolTab;
  busy: boolean;
  setBusy: (value: boolean) => void;
  onRemove: (id: number) => void;
  reportStates: Record<number, WatchReportState>;
  setReportStates: React.Dispatch<React.SetStateAction<Record<number, WatchReportState>>>;
}

function Toolbox({ initial, busy, setBusy, onRemove, reportStates, setReportStates }: ToolboxProps) {
  const confirm = useConfirm();
  const [tab, setTab] = React.useState(initial);
  const [page, setPage] = React.useState(1);
  const [watches, setWatches] = React.useState<WatchItem[]>([]);
  const [tasks, setTasks] = React.useState<TaskList>();
  const [drafts, setDrafts] = React.useState<CopyDraftResult[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [revision, refresh] = React.useReducer(n => n + 1, 0);
  const [message, setMessage] = React.useState("");
  const [failed, setFailed] = React.useState(false);
  const [acting, setActing] = React.useState(false);
  const [snapshotVersions, setSnapshotVersions] = React.useState<Record<number, number>>({});
  const [selectedWatch, setSelectedWatch] = React.useState<WatchItem | null>(null);
  const [reportModalWatch, setReportModalWatch] = React.useState<WatchItem | null>(null);
  const pageSize = 8;
  const taskPage = tab === "经营任务" ? page : 1;

  React.useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setFailed(false);
    setMessage("");
    async function load() {
      if (tab === "监控清单") {
        const rows = await workbenchApi.listWatches();
        if (!signal.aborted) setWatches(rows);
      } else if (tab === "经营任务") {
        const result = await workbenchApi.listBusinessTasks(taskPage, signal);
        if (!signal.aborted) setTasks(result);
      } else {
        const rows = await workbenchApi.listCopyHistory();
        if (!signal.aborted) setDrafts(rows);
      }
    }
    load().catch(() => {
      if (!signal.aborted) setFailed(true);
    }).finally(() => {
      if (!signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [tab, taskPage, revision]);

  async function perform(action: () => Promise<string>) {
    setActing(true);
    setBusy(true);
    setMessage("正在处理…");
    try {
      setMessage(await action());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "操作失败，请重试");
    } finally {
      setBusy(false);
      setActing(false);
    }
  }

  async function handleCollectWatch(row: WatchItem) {
    await perform(async () => {
      const result = await workbenchApi.collectWatch(row.id);
      if (result.status === "completed") {
        setSnapshotVersions(prev => ({ ...prev, [row.id]: (prev[row.id] ?? 0) + 1 }));
      }
      return result.detail;
    });
  }

  async function handleGenerateReport(row: WatchItem) {
    const prevState = reportStates[row.id];
    setReportStates(prev => ({
      ...prev,
      [row.id]: { status: "generating", content: prev[row.id]?.content, generatedAt: prev[row.id]?.generatedAt },
    }));
    setMessage(`正在生成「${row.name}」的监控分析报告…`);
    try {
      const res = await workbenchApi.watchReport(row.id);
      const generatedAt = new Date().toLocaleString("zh-CN", { hour12: false });
      setReportStates(prev => ({
        ...prev,
        [row.id]: { status: "ready", content: res.report, generatedAt },
      }));
      setMessage(`已生成「${row.name}」的监控分析报告`);
    } catch (error) {
      setReportStates(prev => {
        const next = { ...prev };
        if (prevState?.content) {
          next[row.id] = { status: "ready", content: prevState.content, generatedAt: prevState.generatedAt };
        } else {
          delete next[row.id];
        }
        return next;
      });
      setMessage(error instanceof Error ? error.message : "生成报告失败，请重试");
    }
  }

  const total = tab === "监控清单" ? watches.length : tab === "经营任务" ? tasks?.total ?? 0 : drafts.length;
  const size = tab === "经营任务" ? tasks?.page_size ?? 20 : pageSize;
  const start = (page - 1) * size;
  const rowStyle = "space-y-2 border-b border-[#E6E4DD] py-4 break-words";
  const titleStyle = "text-sm font-medium text-[#161614]";
  return <Tabs.Root value={tab} onValueChange={value => { setLoading(true); setTab(value as ToolTab); setPage(1); }}
    className="text-xs leading-relaxed text-[#5C5B56]">
    <Tabs.List aria-label="工具箱" className="flex border-b border-[#E6E4DD]">
      {toolTabs.map(name => <Tabs.Trigger key={name} value={name} disabled={acting}
        className="flex-1 border-b-2 border-transparent py-2 data-[state=active]:border-[#0F5C43] data-[state=active]:text-[#0F5C43]">
        {name}
      </Tabs.Trigger>)}
    </Tabs.List>
    <Tabs.Content value={tab} key={tab}>
      {message && <p role="status" className="mt-3 break-words">{message}</p>}
      {loading ? <p role="status" className="py-4">正在读取…</p> : failed ?
        <p role="alert" className="py-4">读取失败。<button className="underline" onClick={refresh}>重新加载</button></p> :
        !total ? <p className="py-4">{tab === "监控清单" ? "还没有关注商品" : "暂无" + tab}</p> : <>
          {tab === "监控清单" && watches.slice(start, start + size).map(row => {
            const reportState = reportStates[row.id];
            const isGeneratingReport = reportState?.status === "generating";
            const hasReadyReport = reportState?.status === "ready" && Boolean(reportState.content);
            return (
            <article key={row.id} className={rowStyle}>
              <button
                type="button"
                onClick={() => setSelectedWatch(row)}
                className="group -mx-2 block w-[calc(100%+1rem)] rounded-md px-2 py-1.5 text-left transition-colors hover:bg-[#F8F7F4]"
              >
                <div className="flex items-start justify-between gap-2">
                  <h3 className={`${titleStyle} group-hover:text-[#0F5C43]`}>{row.name}</h3>
                  <span className="shrink-0 text-[11px] text-[#8A8882] group-hover:text-[#0F5C43]">查看详情</span>
                </div>
                <p className="mt-1">{PLATFORM_LABELS[row.platform] || "其他平台"}　<SnapshotSummary key={snapshotVersions[row.id] ?? 0} id={row.id} /></p>
              </button>
              <div className="flex flex-wrap items-center gap-2.5 pt-0.5">
                <button type="button" className={smallAction} disabled={busy} onClick={() => void handleCollectWatch(row)}>立即采集</button>
                <button
                  type="button"
                  className={smallAction}
                  disabled={busy || isGeneratingReport}
                  onClick={() => void handleGenerateReport(row)}
                >
                  {hasReadyReport ? "重新生成" : "生成报告"}
                </button>
                {reportState && (
                  <button
                    type="button"
                    disabled={isGeneratingReport}
                    onClick={() => setReportModalWatch(row)}
                    className={
                      isGeneratingReport
                        ? "inline-flex cursor-not-allowed items-center gap-1.5 rounded border border-[#E0DDD4] bg-[#F2F1EC] px-3 py-1.5 text-xs text-[#8A8882]"
                        : "inline-flex items-center gap-1.5 rounded border border-[#0F5C43] bg-[#EBF4F0] px-3 py-1.5 text-xs font-medium text-[#0F5C43] hover:bg-[#DFEFE8]"
                    }
                  >
                    {isGeneratingReport && <Loader2 className="h-3.5 w-3.5" />}
                    查看报告
                  </button>
                )}
                <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={async () => {
                  if (!await confirm({ title: `移除「${row.name}」？`, description: "该监控的全部快照也会删除。" })) return;
                  void perform(async () => {
                    await workbenchApi.deleteWatch(row.id);
                    onRemove(row.id);
                    setWatches(rows => rows.filter(item => item.id !== row.id));
                    setReportStates(prev => {
                      const next = { ...prev };
                      delete next[row.id];
                      return next;
                    });
                    if (selectedWatch?.id === row.id) setSelectedWatch(null);
                    if (reportModalWatch?.id === row.id) setReportModalWatch(null);
                    if (start && total === start + 1) setPage(page - 1);
                    return "已移除监控";
                  });
                }}>移除</button>
              </div>
            </article>);
          })}
          {tab === "经营任务" && tasks?.items.map(task => {
            const taskActionFeedback: Record<"approve" | "renew" | "deny" | "pause" | "resume" | "cancel" | "retry", string> = {
              approve: "已批准执行",
              renew: "已重新发起审批请求",
              deny: "已拒绝该经营任务",
              pause: "已暂停执行",
              resume: "已恢复执行",
              cancel: "已取消该经营任务",
              retry: "已重新提交执行",
            };
            const runTaskAction = async (action: "approve" | "renew" | "deny" | "pause" | "resume" | "cancel" | "retry") => {
              if ((action === "deny" || action === "cancel") && !await confirm({ title: `确认${action === "deny" ? "拒绝" : "取消"}「${task.goal || task.sku}」？` })) {
                return;
              }
              void perform(async () => {
                await workbenchApi.actBusinessTask(task.case_id, { version: task.version, action });
                refresh();
                return taskActionFeedback[action];
              });
            };
            const primaryAction = "rounded border border-[#0F5C43] bg-[#EBF4F0] px-3 py-1.5 text-xs font-medium text-[#0F5C43] hover:bg-[#DFEFE8] disabled:opacity-50";
            const statusTone =
              task.approval_expired || task.status === "blocked" || task.status === "denied"
                ? "text-[#B83B2A]"
                : task.status === "cancelled" || task.status === "paused"
                  ? "text-[#8A8882]"
                  : "text-[#0F5C43]";
            return <article key={task.case_id} className={rowStyle}>
              <div className="flex items-start justify-between gap-2">
                <h3 className={titleStyle}>{task.goal || task.summary || "经营任务"}</h3>
                <span className={`shrink-0 font-medium ${statusTone}`}>
                  {task.approval_expired ? "审批已过期" : taskLabels[task.status]}
                </span>
              </div>
              <p>店铺　{task.store}　·　商品　{task.sku}</p>
              <p className="text-[#8A8882] tabular-nums">
                进度 {task.completed_steps}/4 步 · 观察期 {task.days} 天
                {task.message ? ` · ${task.message}` : ""}
              </p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {task.status === "waiting_approval" && !task.approval_expired && <>
                  <button type="button" className={primaryAction} disabled={busy} onClick={() => runTaskAction("approve")}>批准执行</button>
                  <button type="button" className={smallAction} disabled={busy} onClick={() => runTaskAction("deny")}>拒绝</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
                {task.status === "waiting_approval" && task.approval_expired && <>
                  <button type="button" className={primaryAction} disabled={busy} onClick={() => runTaskAction("renew")}>重新发起审批</button>
                  <button type="button" className={smallAction} disabled={busy} onClick={() => runTaskAction("deny")}>拒绝</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
                {task.status === "waiting_scope" && <>
                  <button type="button" className={smallAction} disabled={busy} onClick={() => runTaskAction("deny")}>拒绝</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
                {(task.status === "ready" || task.status === "running" || task.status === "waiting_review") && <>
                  <button type="button" className={smallAction} disabled={busy} onClick={() => runTaskAction("pause")}>暂停</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
                {task.status === "paused" && <>
                  <button type="button" className={primaryAction} disabled={busy} onClick={() => runTaskAction("resume")}>恢复执行</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
                {task.status === "blocked" && <>
                  <button type="button" className={primaryAction} disabled={busy} onClick={() => runTaskAction("retry")}>重试</button>
                  <button type="button" className="ml-auto text-[#934D39] hover:underline disabled:opacity-50" disabled={busy} onClick={() => runTaskAction("cancel")}>取消</button>
                </>}
              </div>
            </article>;
          })}
          {tab === "文案历史" && drafts.slice(start, start + size).map(draft => {
            const bullets = Array.isArray(draft.bullets) ? draft.bullets : [draft.bullets];
            const text = [draft.title, ...bullets, draft.description].filter(Boolean).join("\n");
            return <article key={draft.id} className={rowStyle}>
              <h3 className={titleStyle}>{draft.title || "未命名文案"}</h3>
              <p>{PLATFORM_LABELS[draft.platform || ""] || draft.platform || "通用"}　
                {draft.created_at && new Date(draft.created_at).toLocaleString("zh-CN", { hour12: false })}</p>
              <details><summary className="cursor-pointer">查看全文</summary>
                <p className="whitespace-pre-wrap py-2">{text}</p></details>
              <div className="flex gap-4">
                <button className={smallAction} disabled={busy || !text} onClick={async () => {
                  try { await navigator.clipboard.writeText(text); setMessage("已复制文案"); }
                  catch { setMessage("复制失败，请展开全文手动复制"); }
                }}>一键复制</button>
                <button disabled={busy} onClick={async () => {
                  const id = draft.id;
                  if (!id || !await confirm({ title: "删除这条文案历史？" })) return;
                  void perform(async () => {
                    await workbenchApi.deleteCopyHistory(id);
                    setDrafts(rows => rows.filter(item => item.id !== id));
                    if (start && total === start + 1) setPage(page - 1);
                    return "已删除文案";
                  });
                }}>删除</button>
              </div>
            </article>;
          })}
          {total > size && <div className="flex items-center justify-between py-4">
            <button disabled={busy || page === 1} className={smallAction} onClick={() => setPage(page - 1)}>上一页</button>
            第 {page} 页，共 {Math.ceil(total / size)} 页
            <button disabled={busy || start + size >= total} className={smallAction} onClick={() => setPage(page + 1)}>下一页</button>
          </div>}
        </>}
    </Tabs.Content>
    <WatchDetailModal
      watch={selectedWatch}
      open={Boolean(selectedWatch)}
      onOpenChange={open => { if (!open) setSelectedWatch(null); }}
      snapshotVersion={selectedWatch ? (snapshotVersions[selectedWatch.id] ?? 0) : 0}
      busy={busy}
      reportState={selectedWatch ? reportStates[selectedWatch.id] : undefined}
      onCollect={row => void handleCollectWatch(row)}
      onGenerateReport={row => void handleGenerateReport(row)}
      onOpenReport={row => setReportModalWatch(row)}
    />
    <WatchReportModal
      watch={reportModalWatch}
      open={Boolean(reportModalWatch)}
      onOpenChange={open => { if (!open) setReportModalWatch(null); }}
      reportState={reportModalWatch ? reportStates[reportModalWatch.id] : undefined}
      onRegenerate={row => void handleGenerateReport(row)}
    />
  </Tabs.Root>;
}

function PlaybookTitle({ name, disabled, onRename }: {
  name: string;
  disabled: boolean;
  onRename: (name: string) => void;
}) {
  const [editing, setEditing] = React.useState(false);

  return (
    <h1 className="text-[16px] font-semibold leading-snug text-[#161614]">
      {editing ? (
        <input
          autoFocus
          aria-label="方案名称"
          className="-mx-1 block w-full rounded bg-transparent px-1 outline-1 outline-[#C9C7BF]"
          defaultValue={name}
          onFocus={e => e.currentTarget.select()}
          onKeyDown={e => {
            if (e.nativeEvent.isComposing || (e.key !== "Enter" && e.key !== "Escape")) return;
            e.preventDefault();
            if (e.key === "Escape") e.currentTarget.value = name;
            e.currentTarget.blur();
          }}
          onBlur={e => {
            setEditing(false);
            if (e.currentTarget.value === name) return;
            const trimmed = e.currentTarget.value.trim();
            if (trimmed && trimmed !== name) onRename(trimmed);
          }}
        />
      ) : (
        <button
          type="button"
          disabled={disabled}
          title="点击重命名"
          className="-mx-1 block max-w-full break-words rounded px-1 text-left enabled:hover:bg-[#F5F4EF]"
          onClick={() => setEditing(true)}
        >
          {name}
        </button>
      )}
    </h1>
  );
}

const sidebarKey = "aura.workbench.sidebarWidth";
const defaultWidth = 380;

function clampSidebar(width: number) {
  const max = Math.min(760, Math.max(360, window.innerWidth - 360));
  return Math.max(280, Math.min(max, Math.round(width)));
}

function useSidebarWidth() {
  const [preferred, setPreferred] = React.useState(() => {
    try {
      const stored = localStorage.getItem(sidebarKey);
      if (stored?.trim() && Number.isFinite(Number(stored))) return Number(stored);
    } catch { /* 浏览器可能禁用本地存储 */ }
    return defaultWidth;
  });
  const [width, setWidth] = React.useState(() => clampSidebar(preferred));
  const [dragging, setDragging] = React.useState(false);
  const drag = React.useRef<{ id: number; x: number; width: number } | null>(null);

  React.useEffect(() => {
    const resize = () => setWidth(clampSidebar(preferred));
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [preferred]);

  function save(value: number) {
    const next = clampSidebar(value);
    setWidth(next);
    setPreferred(next);
    try { localStorage.setItem(sidebarKey, String(next)); } catch { /* 当前页面仍可调整 */ }
  }

  function finish() {
    drag.current = null;
    setDragging(false);
  }

  const handlers: React.HTMLAttributes<HTMLDivElement> = {
    onPointerDown(event) {
      if (event.button !== 0 || drag.current) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { id: event.pointerId, x: event.clientX, width };
      setDragging(true);
    },
    onPointerMove(event) {
      const start = drag.current;
      if (start?.id === event.pointerId) setWidth(clampSidebar(start.width + event.clientX - start.x));
    },
    onPointerUp(event) {
      const start = drag.current;
      if (start?.id !== event.pointerId) return;
      save(start.width + event.clientX - start.x);
      finish();
    },
    onLostPointerCapture(event) {
      if (drag.current?.id !== event.pointerId) return;
      setWidth(clampSidebar(preferred));
      finish();
    },
    onDoubleClick: () => save(defaultWidth),
    onKeyDown(event) {
      if (event.key === "ArrowLeft") save(width - 16);
      else if (event.key === "ArrowRight") save(width + 16);
      else if (event.key === "Home") save(defaultWidth);
      else return;
      event.preventDefault();
    },
  };
  return { width, dragging, handlers };
}

export function WorkbenchPage() {
  return <WorkbenchMotionRoot><ConfirmDialog><WorkbenchContent /></ConfirmDialog></WorkbenchMotionRoot>;
}

function WorkbenchContent() {
  const confirm = useConfirm();
  const sidebar = useSidebarWidth();
  const navigate = useNavigate();
  const user = getStoredUser();
  const selectionKey = "workbench.selected." + user?.username;

  const [boot, setBoot] = React.useState<BootstrapResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [currentPlan, setPlaybook] = React.useState<Playbook | null>(null);
  const [runInstances, setRunInstances] = React.useState<RunInstance[]>([]);
  const [archiveQuery, setArchiveQuery] = React.useState("");
  const [historyError, setHistoryError] = React.useState("");
  const [viewingInstance, setViewingInstance] = React.useState<RunInstance>();
  const originalPlan = boot?.saved_playbooks.find(plan => plan.id === viewingInstance?.playbook_id);
  const tourKey = "aura_onboarding_done:" + user?.username;
  const [tourStep, setTourStep] = React.useState<TourStep | undefined>(() => {
    try { return user && !localStorage.getItem(tourKey) ? "welcome" : undefined; }
    catch { return undefined; }
  });
  const [skippedFeedback, setSkippedFeedback] = React.useState<TourStep>();
  const [unlockedStep, setUnlockedStep] = React.useState<3 | 6 | 7>();
  function markTourDone() {
    try { localStorage.setItem(tourKey, "1"); } catch { /* 浏览器可能禁用本地存储 */ }
  }
  const [settingsTab, setSettingsTab] = React.useState("我的店铺");
  function selectSettingsTab(tab: string) {
    setSettingsTab(tab);
    if (tourStep === 3 && tab === "采集源（MCP）") setUnlockedStep(3);
  }
  const [demoPlan, setDemoPlan] = React.useState<Playbook>();
  // 保留应用前的草案，回退预览不改动已保存方案的应用状态。
  const [demoDraft, setDemoDraft] = React.useState<PlanDraftState>();
  const [demoInput, setDemoInput] = React.useState("");
  const [demoImages, setDemoImages] = React.useState<string[]>([]);
  const finishImport = React.useCallback(() => {
    setSettingsTab("模型与 API");
    setTourStep(3);
  }, []);
  const playbook = demoPlan ?? (viewingInstance
    ? { ...emptyWorkspace(), ...viewingInstance.snapshot, id: viewingInstance.id }
    : currentPlan);
  React.useEffect(() => {
    let active = true;
    workbenchApi.listAllRunInstances().then(rows => {
      if (active) setRunInstances(latest =>
        [...latest, ...rows.filter(row => !latest.some(r => r.id === row.id))].slice(0, 50));
    }).catch(() => {
      if (active) setHistoryError("分析档案加载失败，请稍后刷新。");
    });
    return () => { active = false; };
  }, []);
  const activePlan = React.useRef<Playbook | null>(null);
  const [runsByPlan, setRunsByPlan] = React.useState<Record<string, PlanRun>>({});
  const controllers = React.useRef(new Map<string, AbortController>());
  const { running: runningAll, steps, expanded, interrupted, stopped, progress } =
    viewingInstance ? idleRun : runsByPlan[playbook?.id ?? ""] ?? idleRun;
  const anyRunning = Object.values(runsByPlan).some(run => run.running);
  const outputs = { ...playbook?.last_outputs, ...progress };

  function updateRun(id: string, update: (run: PlanRun) => PlanRun) {
    setRunsByPlan(prev => ({ ...prev, [id]: update(prev[id] ?? idleRun) }));
  }

  const freshMessages = React.useRef(new Set<string>());
  const followChat = React.useRef(true);
  const messages = React.useRef<HTMLDivElement>(null);
  const canvas = React.useRef<HTMLElement>(null);
  const [itemBusy, setItemBusy] = React.useState(false);
  const [watchReportStates, setWatchReportStates] = React.useState<Record<number, WatchReportState>>({});
  const [live, setLive] = React.useState(false);

  const [gate, setGate] = React.useState<Confirmation>();
  const editingSettings = Boolean(gate && !playbook?.is_new);
  const [hint, setHint] = React.useState("");
  const [typing, setTyping] = React.useState<{ id: string; text: string }>();
  const confirmation = React.useRef<HTMLElement>(null);
  const liveConfirmation = React.useRef<HTMLDivElement>(null);
  const [customSaving, setCustomSaving] = React.useState(false);
  const [customError, setCustomError] = React.useState("");
  const [writing, setWriting] = React.useState<string>();
  const [creating, setCreating] = React.useState<string>();
  const chat = playbook?.chat_history ?? [];
  const [chatEdit, setChatEdit] = React.useState<{ id: string; text: string }>();
  React.useLayoutEffect(() => {
    freshMessages.current.clear();
  });
  React.useLayoutEffect(() => {
    followChat.current = true;
  }, [playbook?.id]);
  React.useLayoutEffect(() => {
    const node = messages.current;
    if (node && followChat.current) node.scrollTop = node.scrollHeight;
  }, [playbook?.id, chat.length, typing, hint, steps.length, runningAll, Boolean(gate)]);
  const awaitingConfirmation = Boolean(gate && !editingSettings);
  React.useLayoutEffect(() => {
    if (awaitingConfirmation && tourStep !== 8) highlight(confirmation.current);
  }, [awaitingConfirmation, tourStep]);


  function activate(plan: Playbook) {
    activePlan.current = plan;
    try { sessionStorage.setItem(selectionKey, plan.id); } catch { /* 仅记录当前页签选择 */ }
    setPlaybook(plan);
  }

  const [drafts, setDrafts] = React.useState<Record<string, PlanDraftState>>({});
  const [chatImages, setChatImages] = React.useState<Record<string, string[]>>({});
  const [input, setInput] = React.useState("");
  const [composing, setComposing] = React.useState(false);
  const [pendingLiveConfirm, setPendingLiveConfirm] = React.useState(false);

  const structural = compositionIssues(playbook?.blocks ?? [], boot?.modules ?? boot?.registry ?? []);
  const [issue] = structural;
  const missing = playbook ? missingSearch(playbook) : [];
  const warning = missing.length ? missing.map(b => "「" + b.title + "」").join("、") + "缺少品类或商品关键词。" : "";
  const summary = warning + structural.slice(0, 2).map(i => i.message).join("");
  const signature = JSON.stringify([playbook?.id, summary, missing.map(b => b.id), structural.map(i => [i.block.id, i.code])]);
  const [autoCheck, setAutoCheck] = React.useState("");
  React.useEffect(() => {
    setAutoCheck("");
    if (!summary) return;
    const timer = window.setTimeout(() => setAutoCheck(signature), 500);
    return () => window.clearTimeout(timer);
  }, [signature, summary]);
  const stages = Array.from(new Set(playbook?.blocks.map(b => b.stage) ?? []))
    .sort((a, b) => a - b);
  const nextStage = 1 + Math.max(0, ...(playbook?.blocks.map(b => b.stage) ?? []));
  const rail = React.useRef<HTMLDivElement>(null);
  const [drag, setDrag] = React.useState<CardDrag | null>(null);
  const [landedId, setLandedId] = React.useState<string | null>(null);
  const ghostRef = React.useRef<HTMLDivElement | null>(null);
  const dragMotion = React.useRef({ x: 0, y: 0, lastX: 0, tilt: 0 });
  const point = React.useRef({ x: 0, y: 0 });
  const positions = React.useRef(new Map<string, DOMRect>());

  const [fresh, setFresh] = React.useState<Map<string, number>>(new Map());
  function markAdded(previous: Playbook, next: Playbook) {
    const oldIds = new Set(previous.id === next.id ? previous.blocks.map(b => b.id) : []);
    const added = next.blocks.filter(b => !oldIds.has(b.id));
    if (added.length) setFresh(new Map(added.map((b, index) => [b.id, index])));
  }
  React.useEffect(() => {
    if (!fresh.size) return;
    const timer = window.setTimeout(() => setFresh(new Map()), fresh.size * blockStaggerMs + 1000);
    return () => window.clearTimeout(timer);
  }, [fresh]);

  // 模块参数展开与菜单状态
  const [collapsed, setCollapsed] = React.useState<Set<string>>(new Set());
  React.useEffect(() => setCollapsed(new Set()), [playbook?.id]);
  const [expandedParams, setExpandedParams] = React.useState<Record<string, boolean>>({});
  const [addMenuOpen, setAddMenuOpen] = React.useState(false);
  const addMenu = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    if (!addMenuOpen) return;
    function outside(event: PointerEvent) {
      if (event.target instanceof Element && event.target.closest('[aria-labelledby="tour-title"]')) return;
      if (!addMenu.current?.contains(event.target as Node)) setAddMenuOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setAddMenuOpen(false);
      addMenu.current?.querySelector("button")?.focus();
    }
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape);
    };
  }, [addMenuOpen]);
  // 退出动画期间保留原抽屉内容。
  const [drawer, setDrawerContent] = React.useState<"settings" | "archives" | ToolTab>("archives");
  const [drawerOpen, setDrawerOpen] = React.useState(false);
  function setDrawer(next?: typeof drawer) {
    if (next) setDrawerContent(next);
    setDrawerOpen(!!next);
  }

  // 自定义模块创建器状态
  const [customModalOpen, setCustomModalOpen] = React.useState(false);
  const [customName, setCustomName] = React.useState("");
  const [customDesc, setCustomDesc] = React.useState("");
  const [customPrompt, setCustomPrompt] = React.useState("");
  const [customNetwork, setCustomNetwork] = React.useState(false);
  const [customParams, setCustomParams] = React.useState<CustomParamDef[]>([
    { key: "keyword", label: "关键词", default_value: "" },
    { key: "metric", label: "关注指标", default_value: "搜索量" },
  ]);
  const [checkingFeasibility, setCheckingFeasibility] = React.useState(false);
  const [feasibility, setFeasibility] = React.useState<FeasibilityResult | null>(null);

  React.useEffect(() => {
    let active = true;
    workbenchApi
      .bootstrap()
      .then((res) => {
        if (!active) return;
        setBoot(res);
        let selected: string | null = null;
        try { selected = sessionStorage.getItem(selectionKey); } catch { /* 默认打开最近保存的方案 */ }
        const first = res.saved_playbooks.find(p => p.id === selected) ?? res.saved_playbooks[0] ?? emptyWorkspace();
        setLive(first.permissions?.allow_live_mcp ?? res.mcp_connected);
        activate(ordered(first));
        setPendingLiveConfirm(!Object.keys(first.last_outputs ?? {}).length && first.blocks.some((b) => b.needs_approval));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const switchingBlocked = itemBusy || saving || !!gate || composing || !!viewingInstance;
  const executing = runningAll || Object.values(outputs).some(output => output?.status === "running");
  const busy = switchingBlocked || executing;
  const saves = React.useRef(Promise.resolve());
  const remember = React.useCallback((plan: Playbook) => {
    setBoot(prev => prev && { ...prev,
      saved_playbooks: [plan, ...prev.saved_playbooks.filter(p => p.id !== plan.id)],
    });
  }, []);

  const failedPlans = React.useRef(new Set<string>());
  const pendingWrites = React.useRef(0);
  const [unsaved, setUnsaved] = React.useState<Playbook[]>([]);
  // 编辑和单品补查从最新快照合并，按产生顺序写库。
  function queueSave(plan: Playbook) {
    activate(plan);
    setNotice("");
    remember(plan);
    writeSnapshot(plan);
  }

  function retrySave(id: string) {
    const latest = boot?.saved_playbooks.find(p => p.id === id);
    if (latest) writeSnapshot(latest);
  }

  function writeSnapshot(plan: Playbook) {
    pendingWrites.current++;
    setWriting(plan.id);
    saves.current = saves.current.then(async () => {
      try {
        await workbenchApi.savePlaybook(plan);
        failedPlans.current.delete(plan.id);
        setUnsaved(prev => prev.filter(p => p.id !== plan.id));
      } catch {
        failedPlans.current.add(plan.id);
        setUnsaved(prev => [...prev.filter(p => p.id !== plan.id), plan]);
      } finally {
        pendingWrites.current--;
        setCreating(id => id === plan.id ? undefined : id);
        if (!pendingWrites.current) setWriting(undefined);
      }
    });
  }

  React.useEffect(() => {
    function warnIfUnsaved(event: BeforeUnloadEvent) {
      if (!pendingWrites.current && !failedPlans.current.size && !itemBusy && !anyRunning && !composing) return;
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", warnIfUnsaved);
    return () => window.removeEventListener("beforeunload", warnIfUnsaved);
  }, [itemBusy, anyRunning, composing]);

  type Snapshot = Pick<Playbook, "blocks" | "target" | "name">;
  const undoStacks = React.useRef(new Map<string, Snapshot[]>());

  function retainedOutputs(current: Playbook, blocks: PlaybookBlock[]) {
    return Object.fromEntries(blocks.flatMap(block => {
      const old = current.blocks.find(b => b.id === block.id);
      const output = current.last_outputs?.[block.id];
      return output && old && old.params === block.params ? [[block.id, output] as const] : [];
    }));
  }

  function recordEdit(previous: Playbook, next: Playbook) {
    const { blocks, target, name } = previous;
    if (blocks === next.blocks && target === next.target && name === next.name) return;
    const stack = undoStacks.current.get(next.id) ?? [];
    stack.push({ blocks, target, name });
    if (stack.length > 30) stack.shift();
    undoStacks.current.set(next.id, stack);
  }

  React.useEffect(() => {
    function undo(event: KeyboardEvent) {
      if (tourStep) return;
      if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey ||
          event.key.toLowerCase() !== "z" || event.isComposing || event.defaultPrevented) return;
      const focus = document.activeElement;
      if (focus?.closest("input, textarea, select") || (focus instanceof HTMLElement && focus.isContentEditable)) return;
      const current = activePlan.current;
      if (!current || viewingInstance || itemBusy || saving || composing || runningAll || drag) return;
      event.preventDefault();
      const previous = undoStacks.current.get(current.id)?.pop();
      if (!previous) return;
      setGate(undefined);
      setPendingLiveConfirm(previous.blocks.some(block => block.needs_approval));
      updateRun(current.id, () => idleRun);
      const last_outputs = current.target === previous.target ? retainedOutputs(current, previous.blocks) : {};
      queueSave({ ...current, ...previous, last_outputs });
    }
    window.addEventListener("keydown", undo);
    return () => window.removeEventListener("keydown", undo);
  });

  function persistPlaybook(next: Playbook, ranked?: { id: string; output: BlockOutput }) {
    if (busy || !playbook) return;
    const plan = ordered(next);
    if (boot?.presets.some(p => p.id === plan.id)) plan.id = crypto.randomUUID();
    if (next.target.keyword !== playbook.target.keyword || next.target.platform !== playbook.target.platform ||
        next.target.metric !== playbook.target.metric) plan.last_outputs = {};
    else if (next.blocks !== playbook.blocks) {
      plan.last_outputs = retainedOutputs(playbook, next.blocks);
    }
    if (ranked) plan.last_outputs = { ...plan.last_outputs, [ranked.id]: ranked.output };
    markAdded(playbook, plan);
    recordEdit(playbook, { ...next, id: plan.id });
    queueSave(plan);
    return plan;
  }

  function pickUp(e: React.PointerEvent<HTMLButtonElement>, block: PlaybookBlock) {
    const card = e.currentTarget.closest("article");
    if (!card || !rail.current || busy || drag || !e.isPrimary || e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.focus({ preventScroll: true });
    rail.current.setPointerCapture(e.pointerId);
    if (tourStep === 7) setUnlockedStep(7);
    const box = card.getBoundingClientRect();
    point.current = { x: e.clientX, y: e.clientY };
    dragMotion.current = { x: e.clientX, y: e.clientY, lastX: e.clientX, tilt: 0 };
    setDrag({
      block, pointer: e.pointerId, box, slot: null,
      offsetX: e.clientX - box.left, offsetY: e.clientY - box.top,
    });
  }

  React.useLayoutEffect(() => {
    const old = positions.current;
    const next = new Map<string, DOMRect>();
    rail.current?.querySelectorAll<HTMLElement>("[data-card]").forEach(cell => {
      const id = cell.dataset.card || "";
      const rect = cell.getBoundingClientRect();
      next.set(id, rect);
      const from = old.get(id);
      if (!drag || !from || drag.block.id === id || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const dx = from.left - rect.left;
      const dy = from.top - rect.top;
      if (dx || dy) cell.querySelector("article")?.animate([
        { transform: `translate(${dx}px, ${dy}px)` }, { transform: "translate(0, 0)" },
      ], { duration: 160, easing: "ease-out" });
    });
    positions.current = next;
  }, [drag, playbook]);

  const pointer = drag?.pointer;
  React.useEffect(() => {
    if (pointer === undefined) return;
    const cancel = () => setDrag(null);
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") cancel(); };
    let frame: number;
    let lastPoint: typeof point.current | undefined;
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pane = window.matchMedia("(min-width: 1024px)").matches ? canvas.current : null;
    const scrollTop = () => pane?.scrollTop ?? window.scrollY;
    let lastScroll = scrollTop();
    function follow() {
      const root = rail.current;
      if (!root) return;
      const { x, y } = point.current;
      const m = dragMotion.current;
      const vx = x - m.lastX;
      m.lastX = x;
      const targetTilt = reduceMotion ? 0 : Math.max(-5.5, Math.min(5.5, vx * 0.24));
      m.tilt += (targetTilt - m.tilt) * 0.22;
      if (Math.abs(m.tilt) < 0.05) m.tilt = 0;
      m.x = x;
      m.y = y;
      if (ghostRef.current) {
        ghostRef.current.style.transform =
          `translate3d(${x - 28}px, ${y - 26}px, 0) rotate(${m.tilt.toFixed(2)}deg)`;
      }
      const edge = y < 72 ? y - 72 : Math.max(0, y - window.innerHeight + 56);
      if (edge) (pane ?? window).scrollBy(0, Math.max(-18, Math.min(18, edge / 3)));
      if (point.current !== lastPoint || scrollTop() !== lastScroll) {
        lastPoint = point.current;
        lastScroll = scrollTop();
        const slot = locateSlot(root, x, y);
        setDrag(prev => !prev || (prev.slot?.stage === slot?.stage && prev.slot?.index === slot?.index)
          ? prev : { ...prev, slot });
      }
      frame = requestAnimationFrame(follow);
    }
    frame = requestAnimationFrame(follow);
    window.addEventListener("blur", cancel);
    window.addEventListener("keydown", escape);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("blur", cancel);
      window.removeEventListener("keydown", escape);
    };
  }, [pointer]);

  function insertionZone(before: number) {
    if (!drag) return null;
    // 半级仅用于拖拽排序，保存前由 compactStages 连续编号。
    const stage = before - 0.5;
    const active = drag.slot?.stage === stage;
    const line = active ? "flex-1 border-t border-[#0F5C43]" : "flex-1 border-t border-dashed border-[#0F5C43]";
    return (
      <div data-insert="" data-stage={stage} aria-hidden="true"
        className={"-mx-2 flex h-8 items-center gap-3 px-2 text-xs text-[#0F5C43]" + (active ? " bg-[#EBF4F0]" : "")}>
        <span className={line} />
        松手插入为新阶段
        <span className={line} />
      </div>
    );
  }

  function drop(e: React.PointerEvent<HTMLDivElement>) {
    if (!drag || drag.pointer !== e.pointerId || !playbook) return;
    setDrag(null);
    const slot = locateSlot(e.currentTarget, e.clientX, e.clientY);
    if (!slot || busy || !playbook.blocks.includes(drag.block)) return;
    const blocks = playbook.blocks.filter(b => b !== drag.block);
    const index = blocks.filter(b => b.stage < slot.stage).length + slot.index;
    const samePosition = playbook.blocks.indexOf(drag.block) === index;
    if (samePosition && (slot.stage === drag.block.stage ||
        (!Number.isInteger(slot.stage) && !blocks.some(b => b.stage === drag.block.stage)))) return;
    blocks.splice(index, 0, { ...drag.block, stage: slot.stage });
    const droppedId = drag.block.id;
    setLandedId(droppedId);
    window.setTimeout(() => setLandedId(prev => prev === droppedId ? null : prev), 600);
    persistPlaybook({ ...playbook, blocks });
    if (tourStep === 7) setTourStep(8);
  }

  function moveTo(idx: number, target: number) {
    if (!playbook) return;
    if (target < 0 || target >= playbook.blocks.length) return;
    const nextBlocks = [...playbook.blocks];
    const [moved] = nextBlocks.splice(idx, 1);
    nextBlocks.splice(target, 0, { ...moved, stage: playbook.blocks[target].stage });
    persistPlaybook({ ...playbook, blocks: nextBlocks });
  };

  function missingKeyword(plan: Playbook) {
    const [block] = missingSearch(plan);
    if (!block) return false;
    setCollapsed(prev => { const next = new Set(prev); next.delete(block.id); return next; });
    setExpandedParams(prev => ({ ...prev, [block.id]: true }));
    requestAnimationFrame(() => highlight(rail.current?.querySelector<HTMLInputElement>(
      '[data-card="' + CSS.escape(block.id) + '"] input[data-keyword]') ?? null));
    return true;
  }

  async function prepareGate(plan: Playbook) {
    if (missingKeyword(plan) || isWholeStore(plan) || !hasExternalBlocks(plan)) return;
    setSaving(true);
    setHint("正在为你整理检索主词与采集权限……");
    setNotice("");
    try {
      const { questions, recommended_keyword, stripped_model } = await workbenchApi.clarify(plan);
      const terms = [...new Set(questions.flatMap(q => q.options.flatMap(o => o.sub_keywords ?? [])))];
      const focuses = questions[1]?.options.map(o => o.label) ?? [];
      const online = Boolean(boot?.mcp_connected);
      const rawKw = (plan.target.keyword || plan.target.sku || "").trim();
      const searchKeyword = (recommended_keyword || rawKw).trim();
      setNotice("请在右侧顶部确认卡片中核对检索词与采集权限。");
      setGate({
        terms, custom: [], draft: "", selected: [], focuses, focus: focuses[0] ?? "",
        permissions: { ...localOnly, allow_live_mcp: online },
        searchKeyword,
        originalKeyword: rawKw,
        strippedModel: Boolean(stripped_model && searchKeyword && searchKeyword !== rawKw),
      });
    } catch {
      setNotice("暂时无法获取检索建议，请点击运行方案重试");
    } finally {
      setHint("");
      setSaving(false);
    }
  }

  async function runAllBlocks(online: boolean, retry?: PlaybookBlock, single = false, concept = false, mode?: "local" | "confirmed") {
    if (editingSettings) setGate(undefined);
    else if (gate) {
      setNotice("请先保存采集权限，或选择仅用本地数据。");
      highlight(confirmation.current);
      return;
    }
    if (!playbook || (busy && !editingSettings)) return;
    if (missingKeyword(playbook)) return;
    if (isWholeStore(playbook) || !hasExternalBlocks(playbook)) {
      const plan = { ...playbook, is_new: false, permissions: localOnly };
      return executePlan(plan, localOnly, retry ? [retry] : plan.blocks, concept, retry?.id);
    }
    if (playbook.is_new && tourStep !== 10) return prepareGate(playbook);
    if (online && !mode && !concept && liveConfirmation.current) {
      setNotice("请在确认卡片中选择立即抓取或仅用本地数据运行。");
      highlight(liveConfirmation.current);
      return;
    }
    const permissions = concept || mode === "local"
      ? localOnly
      : { ...localOnly, ...playbook.permissions, allow_live_mcp: online, force_refresh: false };
    const blocks = retry ? playbook.blocks.filter(b => {
      if (b.id === retry.id) return true;
      if (single) return false;
      if (b.stage < retry.stage) return sources.includes(b.type);
      return b.stage === retry.stage && b.type === "product_list" &&
        (retry.type === "review" || retry.type === "compare");
    }) : playbook.blocks;
    if (tourStep === 10) {
      markTourDone();
      setTourStep("complete");
      return executePlan({ ...playbook, is_new: false, permissions }, permissions, blocks);
    }
    await executePlan(playbook, permissions, blocks, concept, retry?.id);
  }

  function addKeywords() {
    if (!gate || !playbook) return;
    const main = (playbook.target.keyword || playbook.target.sku || "").trim();
    const words = [...new Set(gate.draft.split(/[,，]/).map(word => word.trim()).filter(Boolean))];
    if (!words.length || words.includes(main) || words.some(word => Array.from(word).length > 40)) {
      setGate({ ...gate, warning: "请输入与主词不同的细分词，每个词最多 40 字" });
      return;
    }
    const selected = [...new Set([...gate.selected, ...words])];
    if (selected.length > 3) {
      setGate({ ...gate, warning: "最多选 3 个细分词，请减少输入或取消部分勾选" });
      return;
    }
    const custom = [...new Set([...gate.custom, ...words.filter(word => !gate.terms.includes(word))])];
    updateGate({ ...gate, custom, selected, draft: "", warning: undefined });
  }

  function configuredTarget(playbook: Playbook, gate: Confirmation, permissions: RunPermissions) {
    const nextKw = gate.searchKeyword.trim() || playbook.target.keyword || "";
    return {
      ...playbook.target,
      keyword: nextKw,
      sub_keywords: gate.selected,
      preferences: editingSettings ? playbook.target.preferences : gate.focus ? [gate.focus] : [],
      auto_enrich_top: permissions.allow_vision ? 2 : 0,
    };
  }

  function syncedExternalBlocks(plan: Playbook, gate: Confirmation) {
    const nextKw = gate.searchKeyword.trim();
    const prevKw = (gate.originalKeyword || plan.target.keyword || "").trim();
    if (!nextKw || nextKw === prevKw) return plan.blocks;
    return plan.blocks.map(b => {
      if (!["market_trend", "product_list", "fetch", "compare", "watch_monitor"].includes(b.type)) return b;
      const cur = String(b.params?.keyword ?? "").trim();
      if (!cur || cur === prevKw) return { ...b, params: { ...b.params, keyword: nextKw } };
      return b;
    });
  }

  function updateGate(next: Confirmation) {
    setGate(next);
    if (!editingSettings || !playbook || !gate) return;
    if (next.selected === gate.selected && next.permissions === gate.permissions && next.searchKeyword === gate.searchKeyword) return;
    const permissions = next.permissions;
    setLive(permissions.allow_live_mcp);
    queueSave({
      ...playbook,
      permissions,
      blocks: syncedExternalBlocks(playbook, next),
      target: configuredTarget(playbook, next, permissions),
    });
  }

  async function confirmRun(local: boolean) {
    if (!gate || !playbook || saving) return;
    const permissions = local ? localOnly : gate.permissions;
    const target = configuredTarget(playbook, gate, permissions);
    const blocks = syncedExternalBlocks(playbook, gate);
    const name = playbook.name === "新方案" ? (target.keyword?.trim() || target.sku || "商品") + "选品方案" : playbook.name;
    setSaving(true);
    try {
      await saves.current;
      const saved = await workbenchApi.savePlaybook({
        ...playbook, name, target, blocks, is_new: false,
        permissions,
      });
      recordEdit(playbook, saved);
      remember(saved);
      activate(saved);
      failedPlans.current.delete(saved.id);
      setUnsaved(prev => prev.filter(p => p.id !== saved.id));
      setGate(undefined);
      setLive(permissions.allow_live_mcp);
      setPendingLiveConfirm(false);
      setTourStep(step => step === 8 ? 9 : step);
      setNotice("已保存方案设置，请核对右侧模块后点击「运行方案」开始执行。");
    } catch {
      const warning = "方案保存失败，尚未运行，请重试";
      if (tourStep === 8) setGate(current => current && { ...current, warning });
      else setNotice(warning);
    } finally {
      setSaving(false);
    }
  }

  async function executePlan(plan: Playbook, permissions: RunPermissions, blocks: PlaybookBlock[], concept = false, retryId?: string) {
    const id = plan.id;
    if (controllers.current.has(id)) return;
    const controller = new AbortController();
    controllers.current.set(id, controller);
    const { signal } = controller;
    updateRun(id, () => ({
      ...idleRun, running: true, expanded: true, retryId,
      progress: Object.fromEntries(blocks.map(b => [b.id, { status: "waiting" } as BlockOutput])),
    }));
    setPendingLiveConfirm(false);
    setNotice("");
    const completed: Record<string, BlockOutput> = {};
    function archive(last_outputs: Record<string, BlockOutput>) {
      if (!Object.keys(completed).length) return;
      const { name, target, blocks, permissions } = plan;
      workbenchApi.saveRunInstance(id, { name, target, blocks, permissions, last_outputs }).then(instance => {
        setRunInstances(rows => [instance, ...rows.filter(row => row.id !== instance.id)].slice(0, 50));
      }).catch(() => {
        setHistoryError("分析档案保存失败，当前结果仍可查看。");
      });
    }
    signal.addEventListener("abort", () => {
      controllers.current.delete(id);
      const last_outputs = { ...plan.last_outputs, ...completed };
      // 未完成的重跑不能把上一次的结果当成本次输出。缺省输出按空闲显示。
      for (const block of blocks) {
        if (!completed[block.id]) delete last_outputs[block.id];
      }
      const partial = { ...plan, last_outputs };
      if (activePlan.current?.id === id) activate(partial);
      remember(partial);
      writeSnapshot(partial);
      archive(last_outputs);
      updateRun(id, run => ({
        ...idleRun, stopped: true, expanded: true,
        steps: [...run.steps, { type: "thinking", stage: run.steps.at(-1)?.stage ?? 1,
          text: "已手动停止运行，保留已完成模块的结果" }],
      }));
    }, { once: true });
    try {
      await saves.current;
      if (signal.aborted) return;
      const results = await workbenchApi.runStream({
        playbook: plan, ...permissions, block_ids: blocks.map(b => b.id), allow_concept_draft: concept,
      }, event => {
        if (signal.aborted || event.type === "done" || event.type === "error") return;
        if (event.type === "block_done") {
          completed[event.block_id] = event.output;
          updateRun(id, run => ({ ...run, progress: { ...run.progress, [event.block_id]: event.output } }));
          return;
        }
        updateRun(id, run => ({
          ...run,
          steps: [...run.steps, event],
          progress: event.type === "thinking" ? run.progress : {
            ...run.progress, [event.block_id]: { status: "running", message: event.text },
          },
        }));
      }, signal);
      if (signal.aborted) return;
      if (!results) {
        controller.abort();
        return;
      }
      // 服务端在发送完成事件之前已保存结果。后台完成时只更新对应方案。
      const updated = { ...plan, last_outputs: results };
      archive(results);
      if (activePlan.current?.id === id) activate(updated);
      remember(updated);
      failedPlans.current.delete(id);
      setUnsaved(prev => prev.filter(p => p.id !== id));
      updateRun(id, run => ({ ...run, running: false, expanded: false, progress: {} }));
    } catch {
      if (signal.aborted) return;
      const partial = { ...plan, last_outputs: { ...plan.last_outputs, ...completed } };
      archive(partial.last_outputs);
      if (activePlan.current?.id === id) activate(partial);
      remember(partial);
      failedPlans.current.add(id);
      setUnsaved(prev => [...prev.filter(p => p.id !== id), partial]);
      updateRun(id, run => ({ ...run, running: false, interrupted: true, progress: {} }));
    } finally {
      if (controllers.current.get(id) === controller) controllers.current.delete(id);
    }
  }

  async function removeInstance(instance: RunInstance) {
    if (!await confirm({ title: `删除「${instance.snapshot.name}」的这份分析档案？` })) return;
    try {
      await workbenchApi.deleteRunInstance(instance.id);
      setRunInstances(rows => rows.filter(row => row.id !== instance.id));
      setViewingInstance(current => current?.id === instance.id ? undefined : current);
      setHistoryError("");
    } catch {
      setHistoryError("分析档案删除失败，请稍后重试。");
    }
  }

  function saveArchive(instance: RunInstance, original?: Playbook) {
    const plan = ordered({
      ...(original ?? emptyWorkspace()),
      ...instance.snapshot,
      id: original?.id ?? crypto.randomUUID(),
      name: original?.name ?? instance.snapshot.name + "（副本）",
      is_new: false,
    });
    undoStacks.current.delete(plan.id);
    updateRun(plan.id, () => idleRun);
    queueSave(plan);
    setLive(plan.permissions?.allow_live_mcp ?? false);
    setPendingLiveConfirm(false);
    setExpandedParams({});
    setCollapsed(new Set());
    setAddMenuOpen(false);
    setChatEdit(undefined);
    setDrawer(undefined);
    setViewingInstance(undefined);
    canvas.current?.scrollTo(0, 0);
  }

  const handleSelectPreset = (preset: Playbook) => {
    if (switchingBlocked) return;
    setChatEdit(undefined);
    setNotice("");
    const plan = boot?.saved_playbooks.find(p => p.id === preset.id) ?? preset;
    setLive(plan.permissions?.allow_live_mcp ?? Boolean(boot?.mcp_connected));
    setFresh(new Map());
    activate(ordered(plan));
    setExpandedParams({});
    canvas.current?.scrollTo(0, 0);
    setPendingLiveConfirm(!Object.keys(plan.last_outputs ?? {}).length && plan.blocks.some(b => b.needs_approval));
  };

  function createPlan() {
    if (!boot || switchingBlocked) return;
    const next = newPlan();
    handleSelectPreset(next);
    setCreating(next.id);
    queueSave(next);
  }

  async function removePlan(plan: Playbook) {
    if (!boot || switchingBlocked || runsByPlan[plan.id]?.running || !await confirm({ title: `删除「${plan.name}」？`, description: "已归档的分析结果会保留。" })) return;
    setSaving(true);
    try {
      await saves.current;
      await workbenchApi.deletePlaybook(plan.id);
      undoStacks.current.delete(plan.id);
      setBoot(prev => prev && { ...prev, saved_playbooks: prev.saved_playbooks.filter(p => p.id !== plan.id) });
      setRunsByPlan(prev => { const next = { ...prev }; delete next[plan.id]; return next; });
      failedPlans.current.delete(plan.id);
      setUnsaved(prev => prev.filter(p => p.id !== plan.id));
      if (playbook?.id === plan.id) {
        setInput("");
        setAddMenuOpen(false);
        handleSelectPreset(boot.saved_playbooks.find(p => p.id !== plan.id) ?? emptyWorkspace());
      }
      setNotice("");
    } catch {
      setNotice("删除失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  }

  function withdrawMessage(idx: number) {
    if (!currentPlan || busy) return;
    const count = chat[idx].role === "user" && chat[idx + 1]?.role === "assistant" ? 2 : 1;
    setChatEdit(undefined);
    const updateHistory = !currentPlan.id ? activate : queueSave;
    updateHistory({ ...currentPlan, chat_history: [...chat.slice(0, idx), ...chat.slice(idx + count)] });
  }

  async function applyDraft(draft: PlanDraftState) {
    if (tourStep === 5 && demoPlan?.id === draft.playbook.id) {
      setDemoPlan(undefined);
      setViewingInstance(undefined);
      setGate(undefined);
      setPendingLiveConfirm(false);
      setLive(Boolean(boot?.mcp_connected));
      setChatEdit(undefined);
      setDrafts(prev => ({ ...prev, [draft.messageId]: { ...draft, status: "applied" } }));
      markAdded(demoPlan, draft.playbook);
      queueSave(draft.playbook);
      setTourStep(6);
      return;
    }
    const current = activePlan.current;
    if (!current || busy) return;
    const next = ordered({
      ...draft.playbook,
      chat_history: current.chat_history ?? draft.playbook.chat_history ?? [],
    });
    updateRun(current.id, () => idleRun);
    setPendingLiveConfirm(false);
    recordEdit(current, next);
    markAdded(current, next);
    setDrafts(prev => ({
      ...prev,
      [draft.messageId]: { ...draft, status: "applied" },
    }));
    queueSave(next);
    if (next.is_new && !missingSearch(next).length && hasExternalBlocks(next)) await prepareGate(next);
    else setPendingLiveConfirm(draft.needsApproval);
  }

  function dismissDraft(messageId: string) {
    setDrafts(prev => prev[messageId] ? { ...prev, [messageId]: { ...prev[messageId], status: "dismissed" } } : prev);
  }

  const handleSend = async (customText?: string, overrideHistory?: ChatItem[], attachedImages?: string[]) => {
    const current = activePlan.current;
    if (!current || !boot) return;
    const text = (customText ?? (demoPlan ? demoInput : input)).trim();
    const images = attachedImages ?? [];
    if ((!text && !images.length) || (demoPlan ? tourStep !== 4 : busy)) return;
    function newMessage(role: ChatItem["role"], content: string, imageCount?: number): ChatItem {
      const id = crypto.randomUUID();
      if (!overrideHistory) freshMessages.current.add(id);
      return imageCount ? { id, role, text: content, image_count: imageCount } : { id, role, text: content };
    }
    const displayText = text || (images.length > 1 ? `请帮我分析这 ${images.length} 张截图` : "请帮我分析这张截图");
    const userMsg = newMessage("user", displayText, images.length || undefined);
    if (images.length) {
      setChatImages(prev => ({ ...prev, [userMsg.id]: images }));
    }
    if (demoPlan) {
      const draft = exampleDraft(demoPlan, boot.registry, userMsg);
      setDemoDraft(draft);
      setDemoPlan({ ...demoPlan, chat_history: draft.playbook.chat_history });
      setDemoInput("");
      setTourStep(5);
      return;
    }
    const baseHistory = overrideHistory ?? chat;
    const playbook = { ...(current.id ? current : newPlan()), chat_history: baseHistory };
    setChatEdit(undefined);
    if (!overrideHistory) setInput("");
    setComposing(true);
    setHint(images.length ? "正在识别图片并整理回复……" : "正在整理回复……");
    const history = [...baseHistory, userMsg];
    const updateHistory = current.id ? queueSave : activate;
    updateHistory({ ...playbook, chat_history: history });
    try {
      const res: Awaited<ReturnType<typeof workbenchApi.compose>> & {
        mode?: "chat" | "plan";
        assistant_reply?: string;
      } = await workbenchApi.compose(text, playbook, "auto", images.length ? images : undefined);
      setHint("");
      const reply = newMessage("assistant", res.assistant_reply ?? res.reply);
      const showReply = async (plan: Playbook) => {
        setTyping({ id: reply.id, text: "" });
        updateHistory(plan);
        const chars = Array.from(reply.text);
        const stride = Math.max(4, Math.ceil(chars.length / 32));
        for (let i = stride; i < chars.length; i += stride) {
          setTyping({ id: reply.id, text: chars.slice(0, i).join("") });
          await new Promise(resolve => window.setTimeout(resolve, 16));
        }
        setTyping(undefined);
      };
      if (res.mode === "chat" || !res.playbook?.blocks?.length) {
        await showReply({ ...playbook, chat_history: [...history, reply] });
        return;
      }
      const next = ordered(res.playbook);
      next.is_new = playbook.is_new || next.is_new;
      const samePlan = next.id === playbook.id;
      if (boot?.presets.some(p => p.id === next.id)) next.id = crypto.randomUUID();
      next.chat_history = [...history, reply];
      if (samePlan && !next.is_new) next.permissions = playbook.permissions;
      next.last_outputs = samePlan && next.target.keyword === playbook.target.keyword &&
        next.target.platform === playbook.target.platform && next.target.store === playbook.target.store &&
        next.target.sku === playbook.target.sku ? { ...playbook.last_outputs } : {};
      for (const block of next.blocks) {
        if (block.type !== "fetch") continue;
        const previous = playbook.blocks.find(b => b.id === block.id);
        if ((previous?.params?.data_source ?? "auto") !== (block.params?.data_source ?? "auto")) {
          delete next.last_outputs[block.id];
        }
      }
      setDrafts(prev => ({
        ...prev,
        [reply.id]: {
          messageId: reply.id,
          playbook: next,
          needsApproval: res.needs_approval,
          status: "pending",
        },
      }));
      await showReply({ ...playbook, chat_history: [...history, reply] });
    } catch {
      updateHistory({ ...playbook, chat_history: [...history, newMessage("assistant", "暂时无法回复，请稍后重试。")] });
    } finally {
      setHint("");
      setTyping(undefined);
      setComposing(false);
    }
  };

  function repairComposition() {
    if (!playbook || !issue) return;
    const { existing, provider, block } = issue;
    // 与拖拽插入阶段共用半级排序，保存时统一连续编号。
    const stage = existing && block.stage > 1 ? block.stage - 1 : block.stage - 0.5;
    const blocks = existing
      ? playbook.blocks.map(b => b === existing ? { ...b, stage } : b)
      : [...playbook.blocks, standardBlock(provider, stage)];
    persistPlaybook({ ...playbook, blocks });
  }

  const handleAddStandardModule = (type: ModuleType) => {
    if (!playbook || !boot || busy) return;
    const def = boot.registry.find((r) => r.type === type);
    if (!def) return;
    const stage = type === "product_list" ? 2 : def.category === "data" ? 1 : def.category === "action" ? 3 : 2;
    const nextBlock = standardBlock(def, stage);
    const nextBlocks = [...playbook.blocks, nextBlock];
    persistPlaybook({ ...playbook, blocks: nextBlocks });
    setAddMenuOpen(false);
    if (tourStep === 6) setTourStep(7);
  };

  const handleAddCustomModuleToPlan = (mod: CustomModuleDef) => {
    if (!playbook || busy) return;
    const defaultParams: Record<string, unknown> = {};
    for (const p of mod.params_schema) {
      if (p.key) defaultParams[p.key] = p.default_value;
    }
    const nextBlock: PlaybookBlock = {
      id: `b_custom_${Date.now()}`,
      stage: 2,
      type: "custom",
      custom_module_id: mod.id,
      param_labels: Object.fromEntries(mod.params_schema.map(p => [p.key, p.label])),
      title: mod.name,
      params: defaultParams,
      prompt_template: mod.prompt_template,
      allow_network: mod.allow_network,
      needs_approval: mod.allow_network,
    };
    persistPlaybook({ ...playbook, blocks: [...playbook.blocks, nextBlock] });
    setAddMenuOpen(false);
    if (tourStep === 6) setTourStep(7);
  };

  const handleCheckFeasibility = async () => {
    if (!customName.trim() || checkingFeasibility) return;
    setCheckingFeasibility(true);
    setFeasibility(null);
    try {
      const res = await workbenchApi.checkCustomModule({
        name: customName.trim(),
        description: customDesc.trim(),
        params_schema: customParams.filter((p) => p.label.trim()),
        prompt_template: customPrompt.trim(),
        allow_network: customNetwork,
      });
      setFeasibility(res);
    } finally {
      setCheckingFeasibility(false);
    }
  };

  const handleSaveCustomModule = async () => {
    if (!customName.trim() || !boot || customSaving) return;
    setCustomSaving(true);
    setCustomError("");
    try {
      const saved = await workbenchApi.saveCustomModule({
        name: customName.trim(),
        description: customDesc.trim(),
        params_schema: customParams.filter((p) => p.label.trim()),
        prompt_template: customPrompt.trim(),
        allow_network: customNetwork,
        feasibility: feasibility || {},
      });
      setBoot(prev => prev && { ...prev, custom_modules: [saved, ...prev.custom_modules] });
      handleAddCustomModuleToPlan(saved);
      setCustomModalOpen(false);
      setCustomName("");
      setCustomDesc("");
      setCustomPrompt("");
      setFeasibility(null);
    } catch {
      setCustomError("模块保存失败，请重试。");
    } finally {
      setCustomSaving(false);
    }
  };

  const handleUpdateBlockParam = (blockId: string, key: string, value: string | number | boolean) => {
    if (!playbook) return;
    const block = playbook.blocks.find(b => b.id === blockId);
    if (!block) return;
    const params = { ...block.params, [key]: value };
    let target = playbook.target;
    if (block.type !== "custom" && key === "keyword" &&
        (!target.keyword?.trim() || target.keyword === (block.params.keyword ?? target.keyword))) {
      target = { ...target, keyword: String(value), sub_keywords: [], preferences: [], auto_enrich_top: 0 };
    }
    if (block.type === "market_insight" && key === "metric" && !value) delete params.metric;
    const blocks = playbook.blocks.map(b => b === block ? { ...b, params } : b);
    const output = playbook.last_outputs?.[blockId];
    const ranked = block.type === "market_trend" && key === "metric" && output?.card_type === "market_trend"
      ? { id: blockId, output: rankMarkets(output, normalizeMetric(value)) } : undefined;
    persistPlaybook({ ...playbook, blocks, target }, ranked);
  };

  const handleRemoveBlock = (id: string) => {
    if (!playbook) return;
    persistPlaybook({ ...playbook, blocks: playbook.blocks.filter((b) => b.id !== id) });
  };

  const handleLogout = async () => {
    if (switchingBlocked || anyRunning || unsaved.length) return;
    await saves.current;
    if (failedPlans.current.size) return;
    clearAuth();
    navigate("/login", { replace: true });
  };

  if (loading || !playbook || !boot) {
    return (
      <div className="min-h-screen bg-[#F8F7F4] text-[#5C5B56] flex items-center justify-center text-sm">
        正在加载工作台……
      </div>
    );
  }

  const allCollapsed = playbook.blocks.length > 0 && playbook.blocks.every(b => collapsed.has(b.id));
  const runTime = (row: RunInstance) => new Date(row.created_at).toLocaleString("zh-CN", { hour12: false });
  const query = archiveQuery.trim().toLowerCase();
  const archives = runInstances.filter(row =>
    row.snapshot.name.toLowerCase().includes(query) || row.summary.toLowerCase().includes(query));
  const archiveBlocked = !!drag || itemBusy || saving || !!gate || composing;
  const canEditChat = !busy && !composing && !viewingInstance;
  const hasOfficialReviews = playbook.blocks.some(block => {
    const items = outputs[block.id]?.data?.items;
    return block.type === "product_list" && Array.isArray(items) && items.some(item =>
      item?.review_source === "KlearData 官方商品评论接口" && Array.isArray(item.reviews) && item.reviews.length > 0);
  });
  const markets = new Set(playbook.blocks.filter(b => b.type === "product_list")
    .map(b => String(b.params?.platform || playbook.target.platform || "all")));
  const estimatePlatform = markets.size > 1 ? "all" : [...markets][0] || playbook.target.platform;
  const canCollect = boot.mcp_connected;
  const paid = playbook.permissions?.allow_paid_detail || playbook.permissions?.allow_paid_reviews;
  function closeSettings() {
    setGate(undefined);
    setNotice("");
    if (tourStep === 8) setTourStep(9);
  }
  const panel = (!demoPlan || tourStep === 8) && gate && (
    <PlanConfirmBar
      panelRef={confirmation}
      playbook={playbook}
      gate={gate}
      editingSettings={editingSettings}
      saving={saving}
      writing={writing === playbook.id}
      unsaved={unsaved.some(p => p.id === playbook.id)}
      estimateText={costEstimate(estimatePlatform, gate.permissions)}
      onUpdate={updateGate}
      onAddKeywords={addKeywords}
      onConfirm={confirmRun}
      onClose={closeSettings}
      tutorial={tourStep === 8}
      onRetrySave={() => retrySave(playbook.id)}
    />
  );
  const customPlans = boot.saved_playbooks;
  const inSettings = tourStep === 2 || tourStep === 3;
  const inTools = tourStep === 9 && drawerOpen;
  const sourcesTab = settingsTab === "采集源（MCP）";
  const tour = tourStep && <OnboardingTour step={tourStep} menuOpen={addMenuOpen && tourStep === 6}
    seenSources={unlockedStep === 3} openedModuleMenu={unlockedStep === 6} triedDrag={unlockedStep === 7}
    settingsOpen={tourStep === 8 && !!gate} dragging={tourStep === 7 && !!drag}
    skipped={tourStep === skippedFeedback}
    toolsOpen={inTools} connected={canCollect && live} showingSources={sourcesTab}
    onBack={() => {
      setUnlockedStep(undefined);
      setSkippedFeedback(undefined);
      switch (tourStep) {
        case 1:
        case 2:
          setDrawerOpen(false);
          setTourStep(tourStep === 1 ? "welcome" : 1);
          break;
        case 3:
          setSettingsTab("我的店铺");
          setDrawer("settings");
          setTourStep(2);
          break;
        case 4:
          setDemoPlan(undefined);
          setSettingsTab("模型与 API");
          setDrawer("settings");
          setTourStep(3);
          break;
        case 5:
          setDemoPlan(plan => plan && { ...plan, chat_history: [] });
          setDemoDraft(undefined);
          setDemoInput("");
          setDemoImages([]);
          setTourStep(4);
          break;
        case 6:
          if (!demoDraft) return;
          setAddMenuOpen(false);
          setDemoPlan({ ...demoDraft.playbook, blocks: [] });
          setTourStep(5);
          break;
        case 7:
          setAddMenuOpen(false);
          setTourStep(6);
          break;
        case 8:
          setGate(undefined);
          setTourStep(7);
          break;
        case 9:
          setDrawerOpen(false);
          setTourStep(8);
          break;
        case 10:
          setDrawerOpen(false);
          setTourStep(9);
          break;
      }
    }}
    onSources={() => selectSettingsTab(sourcesTab ? "模型与 API" : "采集源（MCP）")}
    onAttachSampleImage={dataUrl => {
      if (demoImages.length >= MAX_IMAGES) return false;
      setDemoImages(prev => [...prev, dataUrl].slice(0, MAX_IMAGES));
      return true;
    }}
    onFill={() => {
      setDemoInput(exampleRequest);
      document.querySelector<HTMLTextAreaElement>('[data-tour="composer-box"] textarea')?.focus();
    }}
    onContinue={() => {
      if (tourStep === "welcome") { setSkippedFeedback(undefined); setTourStep(1); }
      if (tourStep === 3) {
        setDrawerOpen(false);
        setDemoPlan({ ...newPlan(), name: "新手示例 · 法式连衣裙" });
        setTourStep(4);
      }
      if (tourStep === 6) {
        setAddMenuOpen(false);
        setSkippedFeedback(7);
        setTourStep(7);
      }
      if (tourStep === 7) {
        setSkippedFeedback(8);
        setTourStep(8);
      }
      if (tourStep === 8 && gate && !saving) {
        closeSettings();
      }
      if (tourStep === 9) {
        setDrawerOpen(false);
        setTourStep(10);
      }
    }}
    onExit={() => {
      if (tourStep === 8) setGate(undefined);
      markTourDone();
      setDrawerOpen(false);
      setAddMenuOpen(false);
      setDemoPlan(undefined);
      setDemoDraft(undefined);
      setDemoInput("");
      setDemoImages([]);
      setTourStep(undefined);
    }} />;
  return (
    <div className="min-h-screen lg:h-screen lg:overflow-hidden bg-[#F8F7F4] text-[#161614] flex flex-col">

      <header className="sticky top-0 z-20 shrink-0 h-14 sm:h-16 px-4 sm:px-8 bg-[#F8F7F4] border-b border-[#E6E4DD] flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 shrink-0">
          <span className="text-lg font-semibold text-[#161614]">AURA</span>
          <span className="border-l border-[#D5D2C9] pl-3 text-sm text-[#5C5B56] hidden sm:inline">商品动向工作台</span>
        </div>

        <div className="flex items-center gap-1">
          <div data-tour="header-tools" className="flex items-center gap-1">
            <button type="button" onClick={() => { setArchiveQuery(""); setDrawer("archives"); }}
              className="whitespace-nowrap rounded-md px-2 py-1.5 text-xs text-[#5C5B56] hover:bg-[#F2F0EB]">
              分析档案（{runInstances.length}）
            </button>
            <button type="button" onClick={() => setDrawer("监控清单")}
              className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-[#5C5B56] hover:bg-[#F2F0EB]">
              <Wrench className="h-4 w-4" strokeWidth={1.6} />工具箱
            </button>
          </div>
          <button data-tour="settings-btn"
            type="button" aria-label="数据源与设置"
            onClick={() => {
              setSettingsTab("我的店铺");
              setDrawer("settings");
              if (tourStep === 1) setTourStep(2);
            }}
            className="text-xs px-2.5 py-1.5 rounded-md text-[#5C5B56] hover:text-[#161614] hover:bg-[#F2F0EB] cursor-pointer transition-colors flex items-center gap-1.5 shrink-0"
          >
            <Settings className="h-4 w-4" strokeWidth={1.6} />
            <span className="hidden sm:inline">数据源与设置</span>
          </button>
        </div>
      </header>

      {/* 双栏主工作区 */}
      <main className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[var(--sidebar-width)_6px_minmax(0,1fr)] lg:grid-rows-1"
        style={{ "--sidebar-width": `${sidebar.width}px`, userSelect: sidebar.dragging ? "none" : undefined } as React.CSSProperties}>
        {/* 左侧：AI 指挥对话 */}
        <aside className="min-w-0 lg:h-full lg:overflow-hidden border-b lg:border-b-0 border-[#E6E4DD] px-5 sm:px-7 py-6 flex flex-col">
          <div className="shrink-0">
            <div className="space-y-2 border-b border-[#E6E4DD] pb-4 text-[13px]">
              <div className="flex items-center justify-between">
                <h2 className="font-medium">方案列表</h2>
                <button type="button" disabled={switchingBlocked || Boolean(creating)} onClick={createPlan}
                  className="active:scale-[0.98] rounded px-2 py-1 hover:bg-[#F2F0EB]">{creating ? "正在新建……" : "新建方案"}</button>
              </div>
              <div className="wb-scroll max-h-44 lg:max-h-[18vh] overflow-y-auto">
                {!customPlans.length && <p className="text-xs text-[#5C5B56]">还没有保存的方案</p>}
                {customPlans.map(plan => (
                  <div key={plan.id} className={`relative flex items-center gap-2 pl-[3px] ${playbook.id === plan.id
                    ? "bg-[#EFEDE7] font-medium" : "hover:bg-[#F2F0EB]"}`}>
                    {playbook.id === plan.id && (
                      <motion.span layoutId="active-plan-bar" transition={{ duration: 0.18, ease: WB_EASE }}
                        className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-full bg-[#161614]" />
                    )}
                    <button type="button" disabled={switchingBlocked} onClick={() => handleSelectPreset(plan)}
                      aria-current={playbook.id === plan.id} className="min-w-0 flex-1 truncate p-2 text-left">
                      {plan.name}{writing === plan.id ? "（正在保存）" : plan.is_new && !isWholeStore(plan) ? "（待确认）" : ""}
                      {plan.target.keyword && !plan.name.includes(plan.target.keyword) ? "　" + plan.target.keyword : ""}
                    </button>
                    {runsByPlan[plan.id]?.running && <span className="shrink-0 text-xs text-[#0F5C43]">运行中</span>}
                    <button type="button" disabled={switchingBlocked || runsByPlan[plan.id]?.running} onClick={() => removePlan(plan)}
                      className="wb-actions p-2 text-xs text-[#5C5B56] hover:text-[#B83B2A]">删除</button>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <div ref={messages} onScroll={({ currentTarget: node }) => {
            followChat.current = node.scrollHeight - node.scrollTop - node.clientHeight <= 32;
          }} className="wb-scroll min-h-0 max-h-[55vh] space-y-5 overflow-y-auto break-words py-4 lg:max-h-none lg:flex-1">
            {viewingInstance && !demoPlan ? <p className="text-[13px] text-[#5C5B56]">返回工作台后可继续对话。</p> : !chat.length && <p className="text-[13px] leading-[1.65] text-[#5C5B56]">
              你可以询问店铺数据、讨论经营思路，或直接描述想搭建的分析方案。
            </p>}
            {chat.map((item, idx) => {
              const userMessage = item.role === "user";
              const draft = demoPlan && demoDraft?.messageId === item.id ? demoDraft : drafts[item.id];
              let prevUserIdx = idx - 1;
              while (prevUserIdx >= 0 && chat[prevUserIdx].role !== "user") prevUserIdx--;
              if (canEditChat && chatEdit?.id === item.id) {
                return <form key={item.id} className="space-y-2 text-xs" onSubmit={event => {
                  event.preventDefault();
                  handleSend(chatEdit.text, chat.slice(0, idx));
                }}>
                  <textarea autoFocus aria-label="编辑消息" rows={3} value={chatEdit.text}
                    onChange={event => setChatEdit({ id: item.id, text: event.target.value })}
                    className="block w-full rounded-md border border-[#D5D2C9] bg-white p-3 text-sm leading-relaxed focus:border-[#0F5C43]" />
                  <button type="submit" disabled={!chatEdit.text.trim()}
                    className="mr-4 rounded bg-[#0F5C43] px-3 py-2 text-white disabled:opacity-50">保存并重发</button>
                  <button type="button" onClick={() => setChatEdit(undefined)}>取消</button>
                </form>;
              }
              const attached = chatImages[item.id];
              return <ChatMessageMotion key={item.id} isNew={freshMessages.current.has(item.id)} className={userMessage ? "ml-auto w-fit max-w-[94%]" : undefined}>
                <div className={"whitespace-pre-wrap break-words text-[13.5px] leading-[1.65] text-[#161614]" +
                  (userMessage ? " rounded-lg bg-[#EFEDE7] px-4 py-3" : "")}>
                  {attached && attached.length > 0 ? (
                    <div className="mb-2 flex flex-wrap gap-2">
                      {attached.map((src, imgIdx) => (
                        <img
                          key={imgIdx}
                          src={src}
                          alt={`已发送截图 ${imgIdx + 1}`}
                          className="h-24 w-auto max-w-[180px] rounded-md border border-[#DFDDD6] bg-white object-cover"
                        />
                      ))}
                    </div>
                  ) : userMessage && item.image_count ? (
                    <div className="mb-1.5 text-[11px] text-[#5C5B56]">
                      已附带 {item.image_count} 张截图
                    </div>
                  ) : null}
                  {typing?.id === item.id ? typing.text : item.text}
                </div>
                {!userMessage && draft && typing?.id !== item.id && (
                  <PlanDraftCard
                    draft={draft}
                    disabled={!demoPlan && (busy || !!viewingInstance)}
                    onApply={() => applyDraft(draft)}
                    onDismiss={() => dismissDraft(item.id)}
                  />
                )}
                {canEditChat && <div className={`wb-actions mt-1 flex gap-4 text-xs text-[#5C5B56] ${userMessage ? "justify-end" : ""}`}>
                  {userMessage ? (
                    <button type="button" className="flex items-center gap-1 py-1 hover:text-[#0F5C43]"
                      onClick={() => setChatEdit({ id: item.id, text: item.text })}><Pencil aria-hidden="true" className="size-3" />编辑</button>
                  ) : prevUserIdx >= 0 && (
                    <button type="button" className="flex items-center gap-1 py-1 hover:text-[#0F5C43]"
                      onClick={() => handleSend(chat[prevUserIdx].text, chat.slice(0, prevUserIdx))}><RotateCw aria-hidden="true" className="size-3" />重新生成</button>
                  )}
                  <button type="button" className="flex items-center gap-1 py-1 hover:text-[#B83B2A]" onClick={() => withdrawMessage(idx)}><Undo2 aria-hidden="true" className="size-3" />撤回</button>
                </div>}
              </ChatMessageMotion>;
            })}

            {hint && <p role="status" className="text-[13px] leading-[1.65] text-[#5C5B56]">{hint}</p>}
            {composing && <div role="status" className="flex items-center gap-1.5 py-2">
              <span className="wb-dot" /><span className="wb-dot" /><span className="wb-dot" />
              <span className="sr-only">正在思考</span>
            </div>}
            {(runningAll || steps.length > 0 || interrupted) && (
              <section className="rounded-lg border border-[#E6E4DD] bg-white p-3 text-[13px] leading-[1.65]">
                <button disabled={runningAll} aria-expanded={expanded} className="text-left font-medium"
                  onClick={() => updateRun(playbook.id, run => ({ ...run, expanded: !run.expanded }))}>
                  {runningAll ? "执行过程" : (stopped ? "已停止" : interrupted ? "执行中断" : "已完成 " + steps.length + " 步分析与工具调用") +
                    (expanded ? "　收起过程" : "　展开查看过程")}
                </button>
                {expanded && <ol className="ml-1 mt-2 space-y-2 border-l border-[#E6E4DD] pl-3 text-[#5C5B56]">
                  {steps.map((step, i) => <li key={i} className="relative">
                    {runningAll && i === steps.length - 1 &&
                      <span className="absolute -left-4 top-2 h-1.5 w-1.5 rounded-full bg-[#161614]" />}
                    <span className={step.type === "tool_done" && !step.ok ? "text-[#B83B2A]" : undefined}>{step.text}</span>
                  </li>)}
                </ol>}
              </section>
            )}
            {!viewingInstance && !runningAll && (() => {
              const ambiguousBlock = playbook.blocks.find(
                b => b.type === "fetch" && outputs[b.id]?.data?.needs_source_choice === true,
              );
              if (!ambiguousBlock) return null;
              const avail = (outputs[ambiguousBlock.id]?.data?.available_sources || {}) as {
                watch?: { name?: string; platform?: string; price?: number | null; points?: number };
                store?: { store?: string; price?: number | null; days?: number };
              };
              const kw = String(ambiguousBlock.params?.keyword || playbook.target.keyword || "当前商品");
              const chooseSource = (choice: "watch" | "store") => {
                if (busy) return;
                const label = choice === "watch" ? "竞品监控快照" : "店铺经营数据";
                const updatedBlock: PlaybookBlock = {
                  ...ambiguousBlock,
                  params: { ...ambiguousBlock.params, data_source: choice },
                };
                const nextBlocks = playbook.blocks.map(b => (b.id === ambiguousBlock.id ? updatedBlock : b));
                const nextChat: ChatItem[] = [
                  ...chat,
                  { id: crypto.randomUUID(), role: "user", text: `「实时商品动向」使用${label}` },
                  { id: crypto.randomUUID(), role: "assistant", text: `好的，已切换为使用${label}并重新加载「${kw}」的价格走势。` },
                ];
                const nextPlan: Playbook = { ...playbook, blocks: nextBlocks, chat_history: nextChat };
                const savedPlan = persistPlaybook(nextPlan);
                if (savedPlan) void executePlan(savedPlan, localOnly, [updatedBlock], false, updatedBlock.id);
              };
              return (
                <div className="rounded-lg px-4 py-3.5 bg-[#FFFFFF] border border-[#E6E4DD] space-y-3">
                  <div className="space-y-1.5">
                    <div className="text-[13px] font-medium text-[#161614]">
                      「{kw}」同时存在两份本地数据，你想用哪一份？
                    </div>
                    <div className="text-xs leading-relaxed text-[#5C5B56] space-y-1">
                      {avail.watch && (
                        <div>
                          · <span className="font-medium text-[#161614]">竞品监控快照</span>：{avail.watch.name}
                          {typeof avail.watch.price === "number" ? `（最新 ¥${avail.watch.price.toFixed(2)}，${avail.watch.points ?? 0} 条快照）` : `（${avail.watch.points ?? 0} 条快照）`}
                        </div>
                      )}
                      {avail.store && (
                        <div>
                          · <span className="font-medium text-[#161614]">店铺经营数据</span>：{avail.store.store}
                          {typeof avail.store.price === "number" ? `（最新均价 ¥${avail.store.price.toFixed(2)}，近 ${avail.store.days ?? 0} 天）` : `（近 ${avail.store.days ?? 0} 天）`}
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => chooseSource("watch")}
                      className="active:scale-[0.98] text-xs font-medium px-3.5 py-2 rounded-md border border-[#0F5C43] bg-[#EBF4F0] text-[#0F5C43] hover:bg-[#DFEFE8] cursor-pointer transition-colors disabled:opacity-50"
                    >
                      使用竞品监控快照
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => chooseSource("store")}
                      className="active:scale-[0.98] text-xs font-medium px-3.5 py-2 rounded-md border border-[#D5D2C9] bg-[#FFFFFF] text-[#161614] hover:bg-[#F8F7F4] cursor-pointer transition-colors disabled:opacity-50"
                    >
                      使用店铺经营数据
                    </button>
                  </div>
                </div>
              );
            })()}
            {!viewingInstance && pendingLiveConfirm && !isWholeStore(playbook) && hasExternalBlocks(playbook) && !runningAll && !Object.keys(outputs).length && !playbook.is_new && (
              <div ref={liveConfirmation} tabIndex={-1} className="rounded-lg px-4 py-3.5 bg-[#FFFFFF] border border-[#E6E4DD] space-y-3">
                <div>
                  <div className="text-[13px] font-medium text-[#161614]">
                    需要确认一次外部实时抓取
                  </div>
                  <div className="text-xs text-[#8A8882] mt-1">
                    针对「{playbook.target.keyword || "当前商品"}」拉取外部行情，不会修改店铺设置
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={busy || !canCollect}
                    onClick={() => runAllBlocks(true, undefined, false, false, "confirmed")}
                    className="active:scale-[0.98] text-xs font-medium px-3.5 py-2 rounded-md bg-[#161614] text-[#FFFFFF] hover:opacity-90 cursor-pointer transition-opacity disabled:opacity-50"
                  >
                    立即抓取并运行
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => runAllBlocks(false, undefined, false, false, "local")}
                    className="active:scale-[0.98] text-xs px-3 py-2 rounded-md bg-[#F8F7F4] border border-[#E6E4DD] text-[#5C5B56] hover:text-[#161614] cursor-pointer transition-colors disabled:opacity-50"
                  >
                    仅用本地数据
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="shrink-0 pt-4 border-t border-[#E6E4DD] space-y-2.5">
            {unsaved.map(plan => <p key={plan.id} role="alert" className="text-xs text-[#B83B2A]">
              「{plan.name}」未保存
              <button type="button" disabled={switchingBlocked || writing === plan.id || runsByPlan[plan.id]?.running} className="active:scale-[0.98] ml-2 underline"
                onClick={() => retrySave(plan.id)}>{writing === plan.id ? "正在保存……" : "重试保存"}</button>
            </p>)}
            {!viewingInstance && summary && autoCheck === signature && (
              <aside role="status" className="rounded-md border border-[#E6E4DD] border-l-2 border-l-[#B83B2A] bg-[#F8F6F1] px-3 py-2.5 text-xs leading-relaxed">
                <div className="mb-1 flex items-center gap-1.5 font-semibold text-[#973323]">
                  <AlertCircle aria-hidden="true" className="size-3.5" />方案待补充
                </div>
                <p className="break-words">{summary}{warning ? "你可以直接在下方输入商品或品类关键词。" : "你可以直接回复「帮我补齐」，我会调整方案。"}</p>
              </aside>
            )}
            <div data-tour="composer-box">
              <ChatComposer key={demoPlan ? "demo" : "regular"}
                imageState={demoPlan ? [demoImages, setDemoImages] : undefined}
                value={demoPlan ? demoInput : input}
                onChange={demoPlan ? setDemoInput : setInput}
                disabled={!demoPlan && (composing || !!viewingInstance)}
                sendingDisabled={!demoPlan && (busy || !!viewingInstance)}
                onSubmit={(text, imgs) => void handleSend(text, undefined, imgs)}
                onTranscribe={async (audio, filename) => {
                  try {
                    const result = await workbenchApi.transcribeAudio(audio, filename);
                    if (!demoPlan || result.text?.trim()) return result;
                  } catch (error) {
                    if (!demoPlan) throw error;
                  }
                  return { text: exampleRequest, model: "demo" };
                }}
              />
            </div>
          </div>
        </aside>

        <div role="separator" aria-orientation="vertical" aria-label="调整左右栏宽度"
          aria-valuemin={280} aria-valuemax={760} aria-valuenow={sidebar.width} tabIndex={0}
          className="hidden lg:flex items-center justify-center cursor-col-resize select-none group touch-none focus-visible:outline-[#0F5C43]"
          {...sidebar.handlers}>
          <span className={`h-full group-hover:w-[2px] group-hover:bg-[#0F5C43] ${sidebar.dragging
            ? "w-[2px] bg-[#0F5C43]" : "w-px bg-[#E6E4DD]"}`} />
        </div>

        {/* 右侧：模块化积木方案轨道 */}
        <section ref={canvas} className="min-w-0 lg:h-full lg:overflow-y-auto wb-scroll px-5 sm:px-9 py-6 flex flex-col justify-between">
          {!playbook.id ? (
            <div className="m-auto max-w-sm py-14 text-center text-[13px] leading-relaxed text-[#5C5B56]">
              <h1 className="mb-2 text-base font-medium text-[#161614]">还没有保存的方案</h1>
              <p>点击左上角「新建方案」，或在左侧输入需求开始搭建。</p>
              <button type="button" disabled={switchingBlocked} onClick={createPlan}
                className="mt-4 rounded border border-[#D5D2C9] px-3 py-2 text-[#161614] hover:bg-white">
                新建空白方案
              </button>
            </div>
          ) : <>
          <div>
            {viewingInstance ? (
              <div className="mb-5 flex flex-wrap items-center gap-3 border-l-2 border-[#0F5C43] bg-white px-4 py-3 text-xs text-[#161614]">
                <p className="min-w-0 flex-auto break-words text-sm leading-relaxed">
                  正在查看分析档案：{viewingInstance.snapshot.name} · {viewingInstance.summary}（{runTime(viewingInstance)}）
                </p>
                <button type="button" className="py-2 underline underline-offset-4" onClick={() => setViewingInstance(undefined)}>
                  返回工作台
                </button>
                <button type="button" className="rounded bg-[#0F5C43] px-3 py-2 text-white" onClick={() => saveArchive(viewingInstance)}>
                  另存为新方案
                </button>
                {originalPlan && <button type="button" disabled={runsByPlan[originalPlan.id]?.running}
                  className="py-2 text-[#0F5C43] disabled:opacity-50" onClick={() => saveArchive(viewingInstance, originalPlan)}>
                  恢复到原方案
                </button>}
              </div>
            ) : <>
            {/* 方案标题与操作 */}
            <div className="pb-5 mb-5 border-b border-[#E6E4DD] flex flex-wrap items-end justify-between gap-4">
              <div className="space-y-2 min-w-0 flex-1">
                <PlaybookTitle
                  key={playbook.id}
                  name={playbook.name}
                  disabled={busy}
                  onRename={trimmed => persistPlaybook({ ...playbook, name: trimmed })}
                />
                {playbook.target.store && <span className="text-xs text-[#161614]">{playbook.target.store}</span>}
              </div>

              <div className="relative flex w-full flex-wrap items-center gap-2 sm:w-auto">
                <div ref={addMenu}>
                  <button type="button" data-tour="add-module-btn" aria-expanded={addMenuOpen} onClick={() => {
                    if (tourStep === 6 && !addMenuOpen) setUnlockedStep(6);
                    setAddMenuOpen(prev => !prev);
                  }}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-3 py-2 text-xs text-[#5C5B56] transition-colors hover:text-[#161614]">
                    <Plus className="size-3.5" strokeWidth={1.8} />
                    添加模块
                  </button>
                  {addMenuOpen && (
                    <div data-tour="module-menu" style={tourStep === 6 ? { maxHeight: "44dvh" } : undefined}
                      className="wb-scroll absolute right-0 top-10 z-30 max-h-[min(420px,60vh)] w-[340px] max-w-[calc(100vw-2rem)] overflow-y-auto rounded-xl border border-[#E6E4DD] bg-white text-xs shadow-[0_12px_32px_rgba(22,22,20,0.10)]">
                      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-[#E6E4DD] bg-white px-4 py-3">
                        <span className="font-semibold">选择模块加入方案</span>
                      </div>
                      {(["data", "analysis", "action", "custom"] as const).map(category => {
                        const items = category === "custom"
                          ? boot.custom_modules.map(mod => ({
                              id: mod.id, type: "custom" as const, title: mod.name,
                              description: mod.description || mod.feasibility?.label || "自定义分析模块",
                              add: () => handleAddCustomModuleToPlan(mod),
                            }))
                          : boot.registry.filter(mod => mod.category === category).map(mod => ({
                              id: mod.type, type: mod.type, title: mod.title, description: mod.description,
                              add: () => handleAddStandardModule(mod.type),
                            }));
                        if (!items.length) return null;
                        return (
                          <section key={category} className="border-b border-[#E6E4DD] p-2 last:border-0">
                            <h3 className="px-2.5 py-1 text-[11px] font-medium uppercase text-[#77756E]">
                              {{ data: "取数", analysis: "分析", action: "产出", custom: "自定义" }[category]}
                            </h3>
                            {items.map(item => (
                              <button key={item.id} type="button" onClick={item.add}
                                className="group flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left hover:bg-[#F8F7F4]">
                                <ModuleIcon type={item.type} />
                                <span className="min-w-0 flex-1 break-words">
                                  <span className="font-medium">{item.title}</span>
                                  <span className="mt-0.5 block text-[11px] leading-relaxed text-[#5C5B56]">{item.description}</span>
                                </span>
                                <Plus aria-hidden="true" className="size-3.5 shrink-0 text-[#0F5C43] opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" />
                              </button>
                            ))}
                          </section>
                        );
                      })}
                    </div>
                  )}
                </div>

                <button type="button" className="py-2 text-xs text-[#5C5B56] hover:text-[#161614]"
                  onClick={() => setCollapsed(allCollapsed ? new Set() : new Set(playbook.blocks.map(b => b.id)))}>
                  {allCollapsed ? "全部展开" : "全部收起"}
                </button>
                <label className="flex items-center gap-2 text-xs text-[#5C5B56]">
                  <input type="checkbox" checked={live && !isWholeStore(playbook)} disabled={busy || !canCollect || isWholeStore(playbook)}
                    className="accent-[#0F5C43]" onChange={e => setLive(e.target.checked)} />
                  外部行情联网抓取
                </label>
                {!canCollect && !isWholeStore(playbook) && <span className="text-xs text-[#5C5B56]">请先配置外部行情源</span>}
                {(tourStep === 8 || (!playbook.is_new && !isWholeStore(playbook) && hasExternalBlocks(playbook))) && (
                  <button type="button" data-tour="plan-settings-btn" aria-expanded={!!gate} disabled={busy && !editingSettings}
                    className="rounded-md border border-[#D5D2C9] px-3 py-2 text-xs hover:bg-[#F2F0EB] disabled:opacity-50"
                    onClick={() => {
                      if (editingSettings) return setGate(undefined);
                      const selected = playbook.target.sub_keywords ?? [];
                      const kw = (playbook.target.keyword || playbook.target.sku || "").trim();
                      setGate({
                        terms: tourStep === 8 ? ["法式碎花连衣裙", "法式收腰连衣裙"] : [],
                        custom: selected, selected, draft: "", focus: tourStep === 8 ? "市场热度" : "",
                        focuses: tourStep === 8 ? ["市场热度", "热销款式", "价格分布"] : [],
                        permissions: { ...localOnly, ...playbook.permissions, allow_live_mcp: live, force_refresh: false },
                        searchKeyword: kw,
                        originalKeyword: kw,
                        strippedModel: false,
                      });
                    }}>方案设置</button>
                )}
                {runningAll ? (
                  <button type="button" onClick={() => controllers.current.get(playbook.id)?.abort()}
                    className="rounded-md border border-[#161614] bg-white px-4 py-2 text-xs font-medium text-[#161614] transition-colors hover:bg-[#F2F0EB]">
                    停止运行
                  </button>
                ) : (
                  <button type="button" disabled={!playbook.blocks.length || (busy && !gate)} data-tour="run-plan-btn"
                    onClick={() => {
                      if (tourStep !== 10) return runAllBlocks(live);
                      return boot.mcp_connected && live
                        ? runAllBlocks(true, undefined, false, false, "confirmed")
                        : runAllBlocks(false, undefined, false, false, "local");
                    }}
                    className="active:scale-[0.98] text-xs font-medium px-4 py-2 rounded-md bg-[#161614] text-[#FFFFFF] hover:opacity-90 cursor-pointer transition-opacity disabled:opacity-50 inline-flex items-center gap-1.5">
                    <Play className="h-3.5 w-3.5" strokeWidth={1.8} />
                    {Object.keys(outputs).length ? "重跑方案" : "运行方案"}
                  </button>
                )}
              </div>
            </div>

            {historyError && <p role="status" className="mb-3 text-xs text-[#B83B2A]">{historyError}</p>}
            {panel && <div className={tourStep === 8 ? "mb-4 max-lg:pb-[42dvh]" : "mb-4"}>{panel}</div>}
            {!editingSettings && (paid || (playbook.permissions?.allow_vision && Boolean(playbook.target.auto_enrich_top))) && <p className="mb-3 text-xs text-[#5C5B56]">
              {paid && playbook.permissions ? "已开启官方查询，" + costEstimate(estimatePlatform, playbook.permissions)
                : "按已确认权限处理最多 " + playbook.target.auto_enrich_top + " 款商品，识图可能消耗额度"}
              <button disabled={busy} className="ml-2 underline" onClick={() =>
                persistPlaybook({ ...playbook, target: { ...playbook.target, auto_enrich_top: 0 },
                  permissions: { ...localOnly, allow_live_mcp: playbook.permissions?.allow_live_mcp ?? live } })
              }>停止自动补查</button>
            </p>}
            {interrupted && <p role="status" className="mb-4 text-sm text-[#B83B2A]">执行中断，结果可能未保存，请核对后再运行</p>}
            {notice && <p role="status" className={`mb-4 text-sm ${notice.startsWith("已保存") ? "text-[#0F5C43]" : "text-[#B83B2A]"}`}>{notice}</p>}
            {!!playbook.target.sub_keywords?.length && <p className="mb-3 text-xs text-[#5C5B56]">
              细分词　{playbook.target.sub_keywords.join("、")}　联网时会额外消耗采集额度
            </p>}
            {!!playbook.target.preferences?.length && <p className="mb-3 text-xs text-[#5C5B56]">
              分析重点　{playbook.target.preferences.join("、")}
            </p>}
            {!issue && warning && <p role="status" className="mb-4 text-sm text-[#B83B2A]">{warning}</p>}
            {issue && (
              <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-l-2 border-[#B83B2A] bg-[#F8F6F1] px-4 py-2 text-sm leading-6">
                <span>{issue.message}</span>
                <button type="button" disabled={busy || !!drag} onClick={repairComposition}
                  className="shrink-0 py-1 font-medium text-[#973323] underline underline-offset-4 disabled:opacity-50">
                  {issue.code === "missing_prerequisite" ? "一键补齐前置" : "自动调整顺序"}
                </button>
              </div>
            )}
            </>}
            {!viewingInstance && !playbook.blocks.length && (
              <div className="mx-auto max-w-sm px-3 py-16 text-center">
                <h2 className="mb-2 text-base font-semibold">当前方案还没有模块</h2>
                <p className="text-[13px] leading-relaxed text-[#5C5B56]">在左侧输入你想分析的品类与目标，或点击右上角「+ 添加模块」自由拼装。</p>
              </div>
            )}
            <div key={viewingInstance?.id ?? playbook.id} ref={rail} data-tour="stage-rail" className={drag ? "" : "space-y-4"}
              onPointerMove={e => {
                if (!drag || e.pointerId !== drag.pointer) return;
                point.current = { x: e.clientX, y: e.clientY };
              }}
              onPointerUp={drop}
              onPointerCancel={e => { if (e.pointerId === pointer) setDrag(null); }}
              onLostPointerCapture={e => { if (e.pointerId === pointer) setDrag(null); }}
            >
              {stages.map(stage => {
                const group = playbook.blocks.filter(b => b.stage === stage);
                if (!group.length) return null;
                const hasResults = group.some(block => outputs[block.id]?.status === "done");
                const slot = drag?.slot?.stage === stage ? drag.slot : null;
                const cells: (PlaybookBlock | null)[] = [...group];
                if (slot && drag) {
                  const source = cells.indexOf(drag.block);
                  if (source >= 0) cells.splice(source, 1);
                  cells.splice(slot.index, 0, source >= 0 ? drag.block : null);
                }
                return (
                  <React.Fragment key={stage}>
                  {insertionZone(stage)}
                  <section data-stage={stage}
                    className={`relative -mx-2 rounded-lg border py-2 pr-2 pl-8 sm:pl-10 transition-colors ${slot ? "border-[#0F5C43]!" : "border-transparent!"}`}>
                    <span aria-hidden="true" className={`absolute left-3 top-9 bottom-0 w-px ${hasResults ? "bg-[#0F5C43]" : "bg-[#D5D2C9]"}`} />
                    <h2 className={`mb-3 flex min-h-6 items-center gap-2 text-xs font-medium ${slot || hasResults ? "text-[#0F5C43]" : "text-[#5C5B56]"}`}>
                      <span className="absolute left-0 grid size-6 place-items-center rounded-md border border-current tabular-nums">
                        <span className="sr-only">阶段 </span>{stageLabel(stage)}
                      </span>
                      {slot ? "松手并入阶段，并行执行" : group.length > 1 ? `${group.length} 个模块并行` : "单独执行"}
                    </h2>
                    <div className={cells.length > 1 ? "grid grid-cols-1 xl:grid-cols-2 gap-4" : ""}>
                      {cells.map(blk => {
                        if (!blk) return (
                          <div key="preview" data-cell="gap" aria-hidden="true"
                            className="flex min-h-[76px] items-center justify-center rounded-lg border border-dashed border-[#0F5C43] bg-[#EBF4F0]/80 px-4 text-xs font-medium text-[#0F5C43]">
                            松手放置到此位置
                          </div>
                        );
                        const idx = playbook.blocks.indexOf(blk);
                        const defaults = boot.registry.find(m => m.type === blk.type)?.default_params ?? {};
                        const params = blk.params ?? {};
                        const keyword = params.keyword ?? playbook.target.keyword ?? "";
                        const platform = params.platform || playbook.target.platform || "all";
                        const metric = normalizeMetric(params.metric || playbook.target.metric);
                        const values = { ...defaults, ...params };
                        const fields = {
                          market_trend: { keyword, platform, metric, days: values.days },
                          product_list: { keyword, platform, limit: values.limit },
                          fetch: { keyword, platform, days: values.days, limit: values.limit, data_source: values.data_source || "auto" },
                          review: { keyword, platform, limit: values.limit, xhs_include_details: values.xhs_include_details },
                          market_insight: { focus: values.focus, metric: params.metric ? normalizeMetric(params.metric) : "" },
                          compare: { keyword, platform, top_k: values.top_k },
                          trend: { days: values.days, store: params.store ?? playbook.target.store, sku: params.sku ?? playbook.target.sku },
                          product_design: { price_tier: values.price_tier, style_note: values.style_note },
                          advice: {}, watch_monitor: { keyword, platform, limit: values.limit }, custom: params,
                        }[blk.type] ?? {};
                        const raw = outputs[blk.id];
                        const out = raw?.card_type === "market_trend" ? rankMarkets(raw, metric) : raw;

                        const isLast = idx === playbook.blocks.length - 1;
                        const isRunning = out?.status === "running";
                        const isDragging = drag?.block === blk;
                        const folded = !viewingInstance && collapsed.has(blk.id);
                        const foldButton = !viewingInstance && (
                          <button type="button" aria-expanded={!folded}
                            className="shrink-0 rounded px-2 py-1 text-xs text-[#5C5B56] hover:bg-[#F2F0EB]"
                            onClick={() => setCollapsed(previous => {
                              const next = new Set(previous);
                              if (next.has(blk.id)) next.delete(blk.id);
                              else next.add(blk.id);
                              return next;
                            })}>
                            {folded ? "展开" : "收起"}
                          </button>
                        );
                        const stagger = !viewingInstance && !isDragging ? fresh.get(blk.id) : undefined;
                        const paramOpen = !!expandedParams[blk.id];

                        return (
                          <div key={blk.id} data-card={blk.id} data-cell={isDragging ? "gap" : "card"} className="flex min-w-0 items-stretch gap-3 sm:gap-4">

                            {isDragging && drag && (
                              <div aria-hidden="true"
                                className={`flex min-h-[76px] flex-1 items-center justify-center rounded-lg border border-dashed px-4 text-xs ${slot ? "border-[#0F5C43] bg-[#EBF4F0]/80 font-medium text-[#0F5C43]" : "border-[#C9C6BC] bg-[#F4F3EE]/60 text-[#8A8882]"}`}>
                                {slot ? "松手放置到此位置" : "原位置"}
                              </div>
                            )}
                            {!isDragging && (
                            <article
                              inert={executing}
                              style={stagger === undefined ? undefined : { animationDelay: `${stagger * blockStaggerMs}ms` }}
                              className={`${stagger === undefined ? "" : "wb-block-enter wb-block-fresh"} ${landedId === blk.id ? "wb-block-land" : ""} relative min-w-0 break-words flex-1 rounded-lg px-4 py-4 bg-[#FFFFFF] border transition-colors ${
                                isRunning ? "border-[#161614]!" : executing
                                  ? "border-[#E6E4DD] opacity-100 pointer-events-none select-none" : "border-[#E6E4DD]"
                              }`}
                            >
                              {isRunning && <div aria-hidden="true" className="wb-scan-line" />}
                              {folded && <div className="flex items-center gap-3">
                                <span className="max-w-[55%] truncate text-sm font-semibold">{blk.title}</span>
                                <span className="min-w-0 flex-1 truncate text-xs text-[#5C5B56]">
                                  {isRunning ? "运行中……" : visibleSource(out?.meta) || visibleSource(out?.message) ||
                                    boot.registry.find(r => r.type === blk.type)?.description || "自定义模块"}
                                </span>
                                {foldButton}
                              </div>}
                              <div hidden={folded}>
                              <div className="flex flex-wrap items-start justify-between gap-3">
                                <div className="flex items-start gap-2.5 min-w-0">
                                  <button
                                    type="button"
                                    disabled={busy}
                                    data-tour="drag-handle"
                                    onPointerDown={e => pickUp(e, blk)}
                                    className="mt-0.5 p-0.5 rounded text-[#8A8882] hover:text-[#161614] cursor-grab active:cursor-grabbing shrink-0 touch-none"
                                    title="拖到阶段之间新建阶段，拖入阶段并行执行"
                                  >
                                    <GripVertical className="h-4 w-4" strokeWidth={1.6} />
                                  </button>
                                  <span className="mt-0.5">
                                    <ModuleIcon type={blk.type} />
                                  </span>
                                  <div className="min-w-0">
                                    <div className="text-sm font-semibold leading-snug text-[#161614]">
                                      {blk.title}
                                    </div>
                                    <div className="text-xs text-[#8A8882] mt-0.5">
                                      {visibleSource(out?.meta) ||
                                        boot.registry.find((r) => r.type === blk.type)?.description ||
                                        "自定义模块"}
                                    </div>
                                  </div>
                                </div>

                                {!viewingInstance && <div className="flex flex-wrap items-center gap-1.5 text-xs">
                                  <select aria-label={blk.title + "的阶段"} value={stage} disabled={busy}
                                    className="rounded border border-[#E6E4DD] bg-white px-1 py-1"
                                    onChange={e => persistPlaybook({ ...playbook, blocks: playbook.blocks.map(b =>
                                      b === blk ? { ...b, stage: Number(e.target.value) } : b
                                    ) })}>
                                    {stages.map(n => <option key={n} value={n}>阶段 {n}</option>)}
                                    <option value={nextStage}>新建阶段 {nextStage}</option>
                                  </select>
                                  <button
                                    type="button"
                                    onClick={() => moveTo(idx, idx - 1)}
                                    disabled={idx === 0}
                                    className="p-1 rounded text-[#8A8882] hover:text-[#161614] disabled:opacity-25 cursor-pointer"
                                    title="上移"
                                  >
                                    <ArrowUp className="h-3.5 w-3.5" strokeWidth={1.6} />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => moveTo(idx, idx + 1)}
                                    disabled={isLast}
                                    className="p-1 rounded text-[#8A8882] hover:text-[#161614] disabled:opacity-25 cursor-pointer"
                                    title="下移"
                                  >
                                    <ArrowDown className="h-3.5 w-3.5" strokeWidth={1.6} />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedParams((prev) => ({ ...prev, [blk.id]: !prev[blk.id] }))
                                    }
                                    className={`px-2 py-1 rounded cursor-pointer transition-colors ${
                                      paramOpen
                                        ? "bg-[#F2F0EB] text-[#161614]"
                                        : "text-[#5C5B56] hover:text-[#161614] hover:bg-[#F8F7F4]"
                                    }`}
                                  >
                                    参数
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busy && !gate}
                                    onClick={() => playbook.is_new ? runAllBlocks(live)
                                      : runAllBlocks(live, blk, true)}
                                    className="active:scale-[0.98] px-2 py-1 rounded text-[#5C5B56] hover:text-[#161614] hover:bg-[#F8F7F4] cursor-pointer transition-colors inline-flex items-center gap-1"
                                  >
                                    <RotateCw className="h-3.5 w-3.5" strokeWidth={1.6} />
                                    {runningAll && runsByPlan[playbook.id]?.retryId === blk.id ? "已触发重跑" : playbook.is_new ? "运行方案" : "重跑"}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleRemoveBlock(blk.id)}
                                    className="px-1.5 py-1 rounded text-[#8A8882] hover:text-[#B83B2A] cursor-pointer transition-colors"
                                  >
                                    移除
                                  </button>
                                  {foldButton}
                                </div>}
                              </div>

                              {/* 可展开的模块参数编辑区 */}
                              {!viewingInstance && paramOpen && (
                                <div className="mt-3 p-3 rounded-md bg-[#F8F7F4] border border-[#E6E4DD] grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                                  {Object.entries(fields || {}).length > 0 ? (
                                    Object.entries(fields).map(([k, v]) => blk.type === "review" && k === "xhs_include_details" ? (
                                      <label key={k} className="flex items-center gap-2 leading-relaxed sm:col-span-2">
                                        <input type="checkbox" checked={v === true} className="accent-[#0F5C43]"
                                          onChange={e => handleUpdateBlockParam(blk.id, k, e.target.checked)} />
                                        小红书同时抓帖子正文与首层评论（耗积分更多）
                                      </label>
                                    ) : (
                                      <label key={k} className="space-y-1 block">
                                        <span className="text-[#5C5B56] block">
                                          {blk.type !== "custom" ? PARAM_LABELS[k] : blk.param_labels?.[k] || boot.custom_modules.find(mod => mod.id === blk.custom_module_id)
                                            ?.params_schema.find(param => param.key === k)?.label ||
                                            PARAM_LABELS[k] || "自定义参数"}
                                        </span>
                                        {k === "platform" && blk.type !== "custom" ? (
                                          <select
                                            value={String(v)}
                                            onChange={(e) =>
                                              handleUpdateBlockParam(blk.id, k, e.target.value)
                                            }
                                            className="w-full px-2.5 py-1.5 rounded bg-[#FFFFFF] border border-[#E6E4DD] text-[#161614] outline-none"
                                          >
                                            <option value="all">不限市场（全平台）</option>
                                            {blk.type === "product_list" && <option value="auto">自动锁定最高热平台</option>}
                                            <option value="tmall">天猫</option>
                                            <option value="jd">京东</option>
                                            <option value="douyin">抖音</option>
                                            <option value="xiaohongshu">小红书</option>
                                          </select>
                                        ) : k === "data_source" && blk.type === "fetch" ? (
                                          <select
                                            value={String(v || "auto")}
                                            onChange={(e) =>
                                              handleUpdateBlockParam(blk.id, k, e.target.value)
                                            }
                                            className="w-full px-2.5 py-1.5 rounded bg-[#FFFFFF] border border-[#E6E4DD] text-[#161614] outline-none"
                                          >
                                            <option value="auto">自动识别（同时存在时询问）</option>
                                            <option value="watch">竞品监控快照</option>
                                            <option value="store">店铺经营数据</option>
                                          </select>
                                        ) : k === "metric" && blk.type !== "custom" ? (
                                          <select
                                            value={String(v)}
                                            onChange={(e) =>
                                              handleUpdateBlockParam(blk.id, k, e.target.value)
                                            }
                                            className="w-full px-2.5 py-1.5 rounded bg-[#FFFFFF] border border-[#E6E4DD] text-[#161614] outline-none"
                                          >
                                            {blk.type === "market_insight" && <option value="">跟随上游指标</option>}
                                            {metrics.map(m => <option key={m}>{m}</option>)}
                                          </select>
                                        ) : (
                                          <>
                                            <input
                                              type={typeof v === "number" ? "number" : "text"}
                                              data-keyword={k === "keyword" ? true : undefined}
                                              list={blk.type === "watch_monitor" && k === "keyword" ? `watch-opts-${blk.id}` : undefined}
                                              placeholder={blk.type === "watch_monitor" && k === "keyword" ? "输入或选择监控清单中的商品" : undefined}
                                              value={String(v ?? "")}
                                              onChange={(e) =>
                                                handleUpdateBlockParam(
                                                  blk.id,
                                                  k,
                                                  typeof v === "number"
                                                    ? Number(e.target.value)
                                                    : e.target.value,
                                                )
                                              }
                                              className="w-full px-2.5 py-1.5 rounded bg-[#FFFFFF] border border-[#E6E4DD] text-[#161614] outline-none focus:border-[#161614]"
                                            />
                                            {blk.type === "watch_monitor" && k === "keyword" && (boot.watches?.length ?? 0) > 0 && (
                                              <datalist id={`watch-opts-${blk.id}`}>
                                                {Array.from(
                                                  new Set(
                                                    (boot.watches ?? []).flatMap(w => [w.product_type, w.name]).filter(Boolean),
                                                  ),
                                                ).map(opt => (
                                                  <option key={opt} value={opt} />
                                                ))}
                                              </datalist>
                                            )}
                                          </>
                                        )}
                                      </label>
                                    ))
                                  ) : (
                                    <div className="text-[#8A8882] sm:col-span-2">
                                      该模块自动承接前序步骤输出，无需额外参数。
                                    </div>
                                  )}
                                </div>
                              )}

                              {out?.concept_draft && <p className="mt-4 text-xs font-medium text-[#B83B2A]">概念草案，未含实测样本</p>}
                              {out?.status === "blocked_no_data" ? (
                                <div className="mt-4 space-y-3 border-t border-[#E6E4DD] pt-3 text-xs">
                                  <p>{visibleSource(out.message) || "暂无可用数据"}</p>
                                  <div className="flex flex-wrap gap-2">
                                    <button disabled={busy || !canCollect} onClick={() => runAllBlocks(true, blk)}
                                      className="rounded bg-[#161614] px-3 py-2 text-white disabled:opacity-50">重新联网抓取上游</button>
                                    <button disabled={busy} className="rounded border border-[#D5D2C9] px-3 py-2"
                                      onClick={() => runAllBlocks(false, blk, true, true)}>
                                      仅凭行业通识生成概念草案
                                    </button>
                                  </div>
                                </div>
                              ) : <OutputBody viewingInstance={viewingInstance} onMetric={m => handleUpdateBlockParam(blk.id, "metric", m)} stores={boot.stores ?? []} hasOfficialReviews={hasOfficialReviews} key={playbook.id} output={out} block={blk}
                                actions={{ busy, setBusy: setItemBusy, target: playbook.target, watches: boot.watches ?? [],
                                  openTasks: () => setDrawer("经营任务"),
                                  rememberWatch: row => setBoot(prev => prev && { ...prev, watches: [row, ...(prev.watches ?? [])] }),
                                  updateHistory(watchId, history) {
                                    const plan = activePlan.current;
                                    const result = plan?.last_outputs?.[blk.id];
                                    if (!plan || !result || !Array.isArray(result.data?.items)) return;
                                    const items = (result.data.items as MonitorItem[]).map(row =>
                                      row.watch_id === watchId ? { ...row, history } : row);
                                    const updated = { ...result, has_data: true, data: { ...result.data, items } };
                                    queueSave({ ...plan, last_outputs: { ...plan.last_outputs, [blk.id]: updated } });
                                  },
                                  update(item, patch) {
                                  const result = activePlan.current?.last_outputs?.[blk.id];
                                  const items = result?.data?.items as WorkbenchItem[] | undefined;
                                  if (!result || !items?.includes(item)) return;
                                  const plan = activePlan.current;
                                  if (!plan) return;
                                  const outputs = { ...plan.last_outputs };
                                  for (const [id, output] of Object.entries(outputs)) {
                                    if (id !== blk.id && !(patch.reviews && item.product_id &&
                                        ["review_card", "product_list"].includes(output.card_type || ""))) continue;
                                    if (!Array.isArray(output.data?.items)) continue;
                                    const rows = (output.data.items as WorkbenchItem[]).map(row => {
                                      if (row === item) return { ...row, ...patch };
                                      if (!patch.reviews || !item.product_id || row.platform !== item.platform ||
                                          row.product_id !== item.product_id) return row;
                                      return { ...row, reviews: patch.reviews, review_source: patch.review_source,
                                        review_cache: patch.review_cache, review_credits: patch.review_credits };
                                    });
                                    outputs[id] = { ...output, data: { ...output.data, items: rows } };
                                  }
                                  queueSave({ ...plan, last_outputs: outputs });
                                } }} />}
                              </div>
                            </article>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </section>
                  </React.Fragment>
                );
              })}
              {insertionZone(nextStage)}
              {drag && (() => {
                const dragged = drag.block;
                const reg = boot.registry.find(r => r.type === dragged.type);
                const out = outputs[dragged.id];
                const kw = String(dragged.params?.keyword || playbook.target.keyword || "").trim();
                const plat = String(dragged.params?.platform || playbook.target.platform || "");
                const metaTag = kw
                  ? `${kw}${plat && plat !== "all" ? ` · ${PLATFORM_LABELS[plat] || plat}` : ""}`
                  : visibleSource(out?.meta) || undefined;
                const activeSlot = drag.slot;
                const targetHint = !activeSlot
                  ? "拖到阶段间或阶段内"
                  : !Number.isInteger(activeSlot.stage)
                    ? "松手新建独立阶段"
                    : `并入阶段 ${stageLabel(activeSlot.stage)} 并行`;
                return (
                  <DragCardGhost
                    ghostRef={ghostRef}
                    icon={<ModuleIcon type={dragged.type} />}
                    title={dragged.title}
                    description={reg?.description || "自定义分析模块"}
                    metaTag={metaTag}
                    stageLabel={stageLabel(dragged.stage)}
                    targetHint={targetHint}
                    hasActiveTarget={Boolean(activeSlot)}
                    initialX={dragMotion.current.x}
                    initialY={dragMotion.current.y}
                  />
                );
              })()}
            </div>
          </div>

          {/* 底部定时巡检条 */}
          {!viewingInstance && <div className="mt-6 pt-4 border-t border-[#E6E4DD] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <button
                type="button"
                role="switch"
                aria-checked={playbook.schedule.enabled}
                onClick={() =>
                  persistPlaybook({
                    ...playbook,
                    schedule: { ...playbook.schedule, enabled: !playbook.schedule.enabled },
                  })
                }
                className={`w-9 h-5 rounded-full relative cursor-pointer transition-colors ${
                  playbook.schedule.enabled ? "bg-[#0F5C43]" : "bg-[#CFCBC2]"
                }`}
              >
                <span
                  className={`block w-3.5 h-3.5 rounded-full bg-[#FFFFFF] absolute top-[3px] transition-transform ${
                    playbook.schedule.enabled ? "translate-x-[19px]" : "translate-x-[3px]"
                  }`}
                />
              </button>
              <span className="text-[13px] font-medium text-[#161614]">定时巡检</span>
              <select
                value={playbook.schedule.interval_minutes}
                onChange={(e) =>
                  persistPlaybook({
                    ...playbook,
                    schedule: { ...playbook.schedule, interval_minutes: Number(e.target.value) },
                  })
                }
                className="text-xs px-2 py-1 rounded-md bg-[#FFFFFF] border border-[#E6E4DD] text-[#5C5B56] outline-none cursor-pointer"
              >
                <option value={30}>每 30 分钟</option>
                <option value={60}>每 1 小时</option>
                <option value={360}>每 6 小时</option>
                <option value={1440}>每天 09:00</option>
              </select>
            </div>
            <span className="text-xs text-[#8A8882]">
              {playbook.schedule.enabled
                ? `波动超过 ${playbook.schedule.threshold_pct ?? 5}% 时提醒`
                : "已暂停自动巡检，仅在你点运行时更新"}
            </span>
          </div>}
          </>}
        </section>
      </main>

      {/* 新建自定义模块弹窗（带 AI 可行性预检） */}
      {customModalOpen && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/25 p-4">
          <div className="w-full max-w-lg rounded-lg bg-[#FFFFFF] border border-[#E6E4DD] p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#161614]">新建自定义模块</h2>
              <button
                type="button"
                disabled={customSaving}
                onClick={() => setCustomModalOpen(false)}
                className="p-1 text-[#8A8882] hover:text-[#161614] cursor-pointer"
              >
                <X className="h-4 w-4" strokeWidth={1.6} />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <label className="block space-y-1">
                <span className="text-[#5C5B56]">模块名称</span>
                <input
                  type="text"
                  value={customName}
                  onChange={(e) => setCustomName(e.target.value)}
                  placeholder="输入模块名称"
                  className="w-full px-3 py-2 rounded-md border border-[#E6E4DD] text-[#161614] outline-none focus:border-[#161614]"
                />
              </label>

              <label className="block space-y-1">
                <span className="text-[#5C5B56]">一句话说明（给这个模块定目标）</span>
                <input
                  type="text"
                  value={customDesc}
                  onChange={(e) => setCustomDesc(e.target.value)}
                  placeholder="简述模块的用途和预期结果"
                  className="w-full px-3 py-2 rounded-md border border-[#E6E4DD] text-[#161614] outline-none focus:border-[#161614]"
                />
              </label>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[#5C5B56]">模块参数（拖入方案后可随时修改）</span>
                  <button
                    type="button"
                    onClick={() =>
                      setCustomParams((prev) => [
                        ...prev,
                        { key: `param_${prev.length + 1}`, label: "", default_value: "" },
                      ])
                    }
                    className="text-[#0F5C43] hover:underline cursor-pointer"
                  >
                    + 加一行参数
                  </button>
                </div>
                {customParams.map((p, idx) => (
                  <div key={p.key} className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      value={p.label}
                      onChange={(e) =>
                        setCustomParams((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)),
                        )
                      }
                      aria-label="参数名称（中文）"
                      placeholder="参数名称（中文）"
                      className="px-2.5 py-1.5 rounded border border-[#E6E4DD] text-[#161614] outline-none"
                    />
                    <input
                      type="text"
                      value={p.default_value}
                      onChange={(e) =>
                        setCustomParams((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, default_value: e.target.value } : x,
                          ),
                        )
                      }
                      aria-label="默认值（中文）"
                      placeholder="默认值（中文）"
                      className="px-2.5 py-1.5 rounded border border-[#E6E4DD] text-[#161614] outline-none"
                    />
                  </div>
                ))}
              </div>

              <label className="block space-y-1">
                <span className="text-[#5C5B56]">执行指令（说明如何处理前序数据）</span>
                <textarea
                  rows={3}
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  placeholder="写明要用的前序数据、分析步骤和输出要求"
                  className="w-full px-3 py-2 rounded-md border border-[#E6E4DD] text-[#161614] outline-none focus:border-[#161614]"
                />
              </label>

              <label className="flex items-center gap-2 text-[#5C5B56] cursor-pointer">
                <input
                  type="checkbox"
                  checked={customNetwork}
                  onChange={(e) => setCustomNetwork(e.target.checked)}
                />
                允许该模块联网查询行情
              </label>

              {/* AI 可行性预检结果框 */}
              {feasibility && (
                <div
                  className={`p-3.5 rounded-md border space-y-1.5 ${
                    feasibility.verdict === "feasible"
                      ? "bg-[#EBF4F0] border-[#B8DACB]"
                      : feasibility.verdict === "partial"
                        ? "bg-[#FEF9C3] border-[#FDE047]"
                        : "bg-[#FBECE9] border-[#F2C4BC]"
                  }`}
                >
                  <div className="font-semibold text-[#161614]">
                    可行性评估：{feasibility.label}
                  </div>
                  <div className="text-[#161614] leading-relaxed">{feasibility.reason}</div>
                  {feasibility.suggestion && (
                    <div className="text-[#5C5B56] leading-relaxed">
                      建议：{feasibility.suggestion}
                    </div>
                  )}
                  {feasibility.suggested_prompt && (
                    <button
                      type="button"
                      onClick={() => {
                        setCustomPrompt(feasibility.suggested_prompt);
                        setCustomNetwork(feasibility.allow_network_recommended);
                      }}
                      className="text-xs font-medium text-[#0F5C43] hover:underline cursor-pointer pt-1"
                    >
                      采用优化后的指令
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="pt-3 border-t border-[#E6E4DD] flex items-center justify-between gap-2">
              <button
                type="button"
                disabled={!customName.trim() || checkingFeasibility}
                onClick={handleCheckFeasibility}
                className="text-xs px-3.5 py-2 rounded-md bg-[#F8F7F4] border border-[#E6E4DD] text-[#161614] hover:border-[#161614] cursor-pointer transition-colors disabled:opacity-50"
              >
                {checkingFeasibility ? "正在评估可行性……" : "评估可行性"}
              </button>
              {customError && <p role="alert" className="text-xs text-[#B83B2A]">{customError}</p>}
              <button
                type="button"
                disabled={customSaving || !customName.trim() || feasibility?.verdict === "infeasible"}
                onClick={handleSaveCustomModule}
                className="active:scale-[0.98] text-xs font-medium px-4 py-2 rounded-md bg-[#161614] text-[#FFFFFF] hover:opacity-90 cursor-pointer transition-opacity disabled:opacity-40"
              >
                {customSaving ? "正在保存……" : "保存并加入方案"}
              </button>
            </div>
          </div>
        </div>
      )}

      {!inSettings && !inTools && tour}
      {drawer === "settings" ? <SettingsDrawer open={drawerOpen} onOpenChange={open => { if (!inSettings) setDrawerOpen(open); }}
        tourStep={tourStep} activeTab={settingsTab} onTabChange={selectSettingsTab} onDemo={finishImport}
        onRestartTour={() => { setDrawerOpen(false); setUnlockedStep(undefined); setTourStep("welcome"); }}
        account={user?.display_name || user?.username || "当前用户"} labels={PLATFORM_LABELS}
        logoutDisabled={switchingBlocked || anyRunning || !!unsaved.length} onLogout={handleLogout}
        onChange={() => {
          void workbenchApi.bootstrap().then(({ stores, mcp_connected, mcp_name, mcp_count }) =>
            setBoot(prev => prev && { ...prev, stores, mcp_connected, mcp_name, mcp_count })
          ).catch(() => setNotice("设置已更新，请刷新页面同步数据源"));
        }}>{inSettings && tour}</SettingsDrawer> : <Dialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
        <Dialog.Portal>
          {!inTools && <Dialog.Overlay className="wb-drawer-overlay fixed inset-0 z-30 bg-black/20" />}
          <Dialog.Content data-tour="tools-drawer" aria-describedby={undefined} style={inTools ? { animation: "none" } : undefined}

            className="wb-drawer-panel wb-scroll fixed inset-y-0 right-0 z-40 flex w-full max-w-[440px] flex-col gap-6 overflow-y-auto border-l border-[#E6E4DD] bg-white p-6 text-[#161614]">
            <div className="flex items-center justify-between">
              <Dialog.Title className="text-base font-semibold">{drawer === "archives" ? "分析档案" : "工具箱"}</Dialog.Title>
              <Dialog.Close data-tour="close-tools" aria-label="关闭" className="p-1 text-[#5C5B56] hover:text-[#161614]">
                <X className="h-4 w-4" strokeWidth={1.6} />
              </Dialog.Close>
            </div>
            {drawer === "archives" ? <div className="space-y-4 text-xs">
              <p className="text-[#5C5B56]">共 {runInstances.length} 份独立归档 · 删除方案不影响档案</p>
              <div className="relative">
                <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[#8A8882]" />
                <input type="search" aria-label="搜索分析档案" placeholder="搜索方案名称或参数" value={archiveQuery}
                  onChange={event => setArchiveQuery(event.target.value)}
                  className="w-full rounded-md border border-[#D5D2C9] bg-[#F8F7F4] pl-9 pr-3 py-2.5 text-sm focus:border-[#0F5C43]" />
              </div>
              {historyError && <p role="alert" className="text-[#B83B2A]">{historyError}</p>}
              {!archives.length && !historyError && <p className="py-4 text-[#5C5B56]">
                {query ? "没有匹配的分析档案" : "暂无分析档案"}
              </p>}
              {archives.map(row => (
                <article key={row.id} className="space-y-2 break-words rounded-md border border-[#E6E4DD] p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="min-w-0 text-sm font-medium">{row.snapshot.name}</h3>
                    {!customPlans.some(plan => plan.id === row.playbook_id) &&
                      <span className="rounded bg-[#F8EEE9] px-2 py-1 text-[#934D39]">原方案已删</span>}
                  </div>
                  <p className="leading-relaxed text-[#5C5B56]">{row.summary}</p>
                  <div className="flex flex-wrap justify-between gap-2 tabular-nums text-[#5C5B56]">
                    <span>{row.snapshot.blocks.length} 个模块</span>
                    <time dateTime={row.created_at}>{runTime(row)}</time>
                  </div>
                  <div className="flex items-center gap-4 flex-wrap border-t border-[#E6E4DD] pt-1">
                    <button type="button" disabled={archiveBlocked} className="py-2 font-medium text-[#0F5C43] disabled:opacity-50"
                      onClick={() => {
                        setDrawer(undefined);
                        setAddMenuOpen(false);
                        setViewingInstance(row);
                        canvas.current?.scrollTo(0, 0);
                      }}>查看档案</button>
                    <button type="button" disabled={archiveBlocked} className="py-2 text-[#5C5B56] hover:text-[#161614] disabled:opacity-50"
                      onClick={() => saveArchive(row)}>另存为方案</button>
                    <button type="button" className="ml-auto py-2 text-[#934D39]" onClick={() => removeInstance(row)}>删除</button>
                  </div>
                </article>
              ))}
            </div> : <Toolbox initial={drawer} busy={itemBusy || executing} setBusy={setItemBusy}
              reportStates={watchReportStates} setReportStates={setWatchReportStates}
              onRemove={id => setBoot(prev => prev && { ...prev, watches: prev.watches.filter(row => row.id !== id) })} />}
            {inTools && tour}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>}
    </div>
  );
}

export default WorkbenchPage;
