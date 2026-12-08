import * as React from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";

export type QueryKind = "social" | "categories" | "monthly" | "ranking" | "detail" | "reviews";
export type PlatformKey = "tmall" | "taobao" | "jd" | "douyin" | "xhs";

export const QUERY_LABELS: Record<QueryKind, string> = {
  social: "讨论样本",
  categories: "类目候选",
  monthly: "月销量趋势",
  ranking: "销量排行",
  detail: "商品属性",
  reviews: "买家评价",
};

export const QUERY_PLATFORMS: Record<QueryKind, PlatformKey[]> = {
  social: ["xhs", "douyin"],
  categories: ["tmall", "jd", "douyin"],
  monthly: ["tmall", "jd", "douyin"],
  ranking: ["tmall", "jd", "douyin"],
  detail: ["tmall", "taobao", "jd", "douyin"],
  reviews: ["tmall", "taobao", "jd"],
};

export const QUERY_GUIDES: Record<QueryKind, string> = {
  social: "采集小红书或抖音的真实种草笔记与用户讨论，适合看卖点与痛点。",
  categories: "先查出平台准确的类目名称，后续查「月度销量趋势」或「热销排行」更精准。",
  monthly: "查看该类目近几个月的销量、销售额与环比趋势（月份留空默认近 2 个完整月）。",
  ranking: "拉取类目下近 1 个完整月的热销 Top 5 榜单与价格带，结果中可直接点击查看单品详情。",
  detail: "根据商品编号查询单个商品的价格、规格属性与主卖点。",
  reviews: "根据商品编号采集买家真实评价，用于分析产品口碑与差评痛点。",
};

export const PLATFORM_LABELS: Record<string, string> = {
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  xhs: "小红书",
  pdd: "拼多多",
  amazon: "亚马逊",
  shopee: "Shopee",
  mcp: "MCP",
};

export const PHASE_LABELS: Record<string, string> = {
  queued: "等待取数",
  running: "取数中",
  finished: "任务完成",
  cancelled: "已取消",
  awaiting_approval: "待确认查询",
  paused: "任务暂停",
};

export const TOOL_LABELS: Record<string, [string, string]> = {
  run: ["执行市场数据查询", "发起一次具体的平台数据查询（如销量、排行、社媒讨论、商品详情等）"],
  discover: ["查看支持的数据目录", "查看该数据源开放了哪些平台、指标和可查操作"],
  task: ["查询任务进度与结果", "按任务编号查看异步采集任务的实时进度，或读取已完成的结果"],
  export: ["导出查询结果文件", "将已完成的查询任务结果导出为文件"],
  cancel: ["取消运行中的任务", "按任务编号中止正在排队或采集中的外部任务"],
  get_pricing: ["查看数据计费标准", "查看不同数据查询接口的积分/额度消耗规则"],
  get_usage: ["查看账户剩余额度", "查询当前账号的接口用量与剩余可用额度"],
  connection_status: ["检查数据源连接状态", "核对当前外部数据源服务是否在线正常"],
  docs: ["查看数据源接口文档", "读取该数据源提供的官方能力说明与参数文档"],
  list_operations: ["查看支持的数据能力", "查看当前数据源开放的查询操作目录"],
  get_operation_schema: ["查看操作说明", "查看某个查询操作支持的参数说明"],
  search_values: ["查找类目 / 品牌原值", "按关键词搜索平台准确的类目名或品牌名"],
  query_metrics: ["查询月度销量与大盘指标", "按类目、品牌或平台查询月度销量/销售额趋势"],
  search_products: ["搜索平台商品", "按关键词在电商平台检索商品列表与编号"],
  get_product_detail: ["获取商品详情", "按商品 ID 查询标题、价格、主图与卖点属性"],
  get_product_reviews: ["获取买家评价", "按商品 ID 拉取买家评论与评分样本"],
  search_social: ["检索社媒种草与讨论", "在小红书或抖音检索热门笔记、互动数与评论"],
  get_task_status: ["查询异步任务进度", "按任务编号读取正在采集中的查询结果"],
  approve_task: ["确认并执行估价任务", "确认外部计费任务继续执行"],
  keyword_research: ["关键词拓展与热度查询", "查询核心词的搜索热度与相关长尾词"],
  "zen-studio--taobao-search-scraper": [
    "淘宝 / 天猫商品搜索（Apify）",
    "按关键词搜索淘宝与天猫在售商品，获取标题、价格、店铺与链接",
  ],
  "zen-studio--taobao-detail-scraper": [
    "淘宝 / 天猫单品详情（Apify）",
    "按商品链接或 ID 抓取淘宝/天猫单品详情与规格信息",
  ],
  "zen-studio--taobao-seller-products-scraper": [
    "淘宝 / 天猫店铺商品（Apify）",
    "抓取指定淘宝或天猫店铺的在售商品列表与价格",
  ],
  "zen-studio--1688-wholesale-scraper": [
    "1688 货源批发搜索（Apify）",
    "按关键词搜索 1688 工厂货源、起批量与批发拿货价",
  ],
  "silentflow--jd-products-scraper": [
    "京东商品搜索与详情（Apify）",
    "按关键词、店铺或商品 ID 抓京东实时价格、品牌、规格、好评率与评价数",
  ],
  "zen-studio--rednote-search-scraper": [
    "小红书笔记搜索（Apify）",
    "按关键词抓取小红书种草笔记、博主信息及点赞/收藏/评论互动数",
  ],
  "zen-studio--douyin-search-scraper": [
    "抖音视频搜索（Apify）",
    "按关键词抓取抖音热门视频、达人信息及点赞/评论/收藏/分享数据",
  ],
  "fetch-actor-details": ["查看采集器说明（Apify）", "查看指定 Apify 采集器的参数说明与计费规则"],
  "get-actor-run": ["查看采集任务进度（Apify）", "按 runId 查询 Apify 异步采集任务状态与数据集 ID"],
  "get-dataset-items": ["读取采集结果明细（Apify）", "按 datasetId 读取已完成采集任务的具体数据条目"],
};

export const FIELD_LABELS: Record<string, string> = {
  keyword: "关键词",
  keywords: "关键词",
  query: "搜索词",
  q: "搜索词",
  platform: "目标平台",
  site: "站点",
  marketplace: "站点",
  operation: "查询操作",
  field: "查询字段",
  category: "类目名称",
  category_l1: "一级类目",
  category_l2: "二级类目",
  category_l3: "三级类目",
  brand: "品牌名称",
  product_id: "商品编号（ID）",
  item_id: "商品编号（ID）",
  sku: "商品编码",
  asin: "ASIN 编号",
  url: "商品链接",
  start: "起始月份",
  end: "结束月份",
  start_date: "开始日期",
  end_date: "结束日期",
  start_month: "起始月份",
  end_month: "结束月份",
  days: "查询天数",
  page: "页码",
  page_num: "页码",
  page_size: "每页条数",
  limit: "返回条数",
  top_k: "返回条数",
  sort: "排序方式",
  order_by: "排序字段",
  include_details: "同时获取详情与评论",
  include_comments: "同时获取评论",
  task_id: "任务编号",
  task_ref: "任务编号",
  filters: "筛选条件",
  metrics: "统计指标",
  group_by: "分组维度",
  input: "查询参数对象",
};

export const ENUM_LABELS: Record<string, string> = {
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  xhs: "小红书",
  pdd: "拼多多",
  amazon: "亚马逊",
  shopee: "Shopee",
  category_l1: "一级类目",
  category_l2: "二级类目",
  category_l3: "三级类目",
  brand: "品牌",
};

export function platformLabel(key: string): string {
  return PLATFORM_LABELS[key] || key;
}

export function formatDataThrough(val: unknown): string | null {
  if (typeof val === "string") {
    const s = val.trim();
    return s || null;
  }
  if (val && typeof val === "object" && !Array.isArray(val)) {
    const entries = Object.entries(val as Record<string, unknown>).filter(
      ([, v]) => typeof v === "string" && v.trim(),
    );
    if (entries.length === 0) return null;
    if (entries.length === 1) return String(entries[0][1]).trim();
    const uniqueVals = Array.from(new Set(entries.map(([, v]) => String(v).trim())));
    if (uniqueVals.length === 1) return uniqueVals[0];
    return entries
      .map(([k, v]) => `${PLATFORM_LABELS[k.toLowerCase()] || k} ${String(v).trim()}`)
      .join(" / ");
  }
  return null;
}

export function describeSourceQueryTags(
  kind: string,
  taskRequest?: Record<string, unknown>,
  source?: Record<string, unknown>,
): string[] {
  const reqInput = (
    (taskRequest?.input ?? source?.input ?? {}) as Record<string, unknown>
  );
  const extraRun = (taskRequest?.extra_run ?? {}) as Record<string, unknown>;
  const tags: string[] = [];

  if (kind === "categories") {
    const field = String(reqInput.field ?? "");
    if (field) tags.push(ENUM_LABELS[field] || field);
    const kw = String(reqInput.kw ?? reqInput.keyword ?? "").trim();
    if (kw) tags.push(`关键词：${kw}`);
    return tags;
  }

  if (kind === "monthly" || kind === "ranking") {
    const filters = Array.isArray(reqInput.filters)
      ? (reqInput.filters as Array<Record<string, unknown>>)
      : [];
    const first = filters[0];
    if (first) {
      const fLabel = ENUM_LABELS[String(first.field ?? "")] || "";
      const fVal = String(first.value ?? "").trim();
      if (fVal) tags.push(fLabel ? `${fLabel}：${fVal}` : fVal);
    }
    const time = (reqInput.time ?? {}) as Record<string, unknown>;
    if (time.start && time.end) {
      tags.push(`${String(time.start)} 至 ${String(time.end)}`);
    } else if (time.last_complete_months) {
      tags.push(`近 ${String(time.last_complete_months)} 个月`);
    }
    return tags;
  }

  if (kind === "social") {
    const q = String(reqInput.query ?? "").trim();
    if (q) tags.push(`关键词：${q}`);
    if (Boolean(reqInput.include_details) || Boolean(extraRun.include_details)) {
      tags.push("含详情与评论");
    }
    return tags;
  }

  if (kind === "detail" || kind === "reviews") {
    const pid = String(
      reqInput.item_id ?? reqInput.product_id ?? reqInput.sku_id ?? "",
    ).trim();
    if (pid) tags.push(`商品 ID：${pid}`);
    if (kind === "reviews") {
      const page = taskRequest?.pages;
      if (typeof page === "number" && page > 0) {
        tags.push(`第 ${page} 页`);
      }
    }
    return tags;
  }

  if (kind === "mcp") {
    for (const [k, v] of Object.entries(reqInput)) {
      if (v == null || v === "" || (Array.isArray(v) && v.length === 0)) continue;
      const label = FIELD_LABELS[k] || k;
      const text = Array.isArray(v)
        ? v.map(String).join("、")
        : typeof v === "object"
          ? JSON.stringify(v)
          : String(v);
      const clipped = text.length > 24 ? `${text.slice(0, 24)}…` : text;
      tags.push(`${label}：${clipped}`);
      if (tags.length >= 2) break;
    }
  }

  return tags;
}

export function summarizeSourceResult(source: Record<string, unknown>): {
  hasData: boolean;
  summaryText: string | null;
} {
  const kind = String(source.kind ?? "");
  const data = source.data as Record<string, unknown> | unknown[] | undefined;
  if (!data) return { hasData: false, summaryText: null };

  if (kind === "social" && !Array.isArray(data)) {
    const posts = Array.isArray(data.posts) ? (data.posts as Array<Record<string, unknown>>) : [];
    const sampleCount = Number(data.sample_posts) || posts.length;
    if (sampleCount > 0) {
      const commentCount = posts.reduce((acc, p) => {
        return acc + (Array.isArray(p.comment_items) ? p.comment_items.length : 0);
      }, 0);
      return {
        hasData: true,
        summaryText:
          commentCount > 0
            ? `返回 ${sampleCount} 条讨论样本（含 ${commentCount} 条评论）`
            : `返回 ${sampleCount} 条讨论样本`,
      };
    }
    return { hasData: false, summaryText: null };
  }

  if (kind === "categories" && Array.isArray(data)) {
    if (data.length === 0) return { hasData: false, summaryText: null };
    const previewNames: string[] = [];
    for (const row of data as Array<Record<string, unknown>>) {
      const v = row?.value ?? row?.raw_value ?? row?.name ?? row?.label;
      if (typeof v === "string" && v.trim()) previewNames.push(v.trim());
      if (previewNames.length >= 3) break;
    }
    const suffix =
      previewNames.length > 0
        ? `（${previewNames.join("、")}${data.length > previewNames.length ? " 等" : ""}）`
        : "";
    return {
      hasData: true,
      summaryText: `返回 ${data.length} 个候选类目${suffix}`,
    };
  }

  if (kind === "monthly" && !Array.isArray(data)) {
    const points = Array.isArray(data.points) ? data.points : [];
    return points.length > 0
      ? { hasData: true, summaryText: `返回 ${points.length} 个月销量趋势` }
      : { hasData: false, summaryText: null };
  }

  if (kind === "ranking" && !Array.isArray(data)) {
    const items = Array.isArray(data.items) ? data.items : [];
    return items.length > 0
      ? { hasData: true, summaryText: `返回 ${items.length} 条热销商品` }
      : { hasData: false, summaryText: null };
  }

  if (kind === "detail" && !Array.isArray(data)) {
    const keys = Object.keys(data);
    return keys.length > 0
      ? { hasData: true, summaryText: `已获取商品详情（${keys.length} 项信息）` }
      : { hasData: false, summaryText: null };
  }

  if (kind === "reviews" && Array.isArray(data)) {
    return data.length > 0
      ? { hasData: true, summaryText: `返回 ${data.length} 条买家评价` }
      : { hasData: false, summaryText: null };
  }

  if (kind === "mcp") {
    if (Array.isArray(data)) {
      return data.length > 0
        ? { hasData: true, summaryText: `返回 ${data.length} 条内容` }
        : { hasData: false, summaryText: null };
    }
    if (typeof data === "object") {
      for (const k of ["items", "rows", "results", "list", "data"]) {
        const arr = (data as Record<string, unknown>)[k];
        if (Array.isArray(arr) && arr.length > 0) {
          return { hasData: true, summaryText: `返回 ${arr.length} 条内容` };
        }
      }
      const keys = Object.keys(data);
      return keys.length > 0
        ? { hasData: true, summaryText: `返回 ${keys.length} 项结果字段` }
        : { hasData: false, summaryText: null };
    }
  }

  return { hasData: false, summaryText: null };
}

export function friendlyToolName(name: string, description = ""): string {
  const exact = TOOL_LABELS[name];
  if (exact) return exact[0];
  const lower = String(name || "").toLowerCase();
  if (lower.includes("review") || lower.includes("comment")) return "买家评价查询";
  if (lower.includes("detail") || lower.includes("item") || lower.includes("asin")) return "商品详情查询";
  if (lower.includes("social") || lower.includes("note") || lower.includes("post")) return "社媒讨论查询";
  if (lower.includes("rank") || lower.includes("top")) return "热销榜单查询";
  if (lower.includes("metric") || lower.includes("sales") || lower.includes("trend")) return "销量趋势查询";
  if (lower.includes("search") || lower.includes("find")) return "关键词 / 商品搜索";
  if (lower.includes("task") || lower.includes("status")) return "任务进度 / 状态查询";
  if (lower.includes("keyword")) return "关键词热度分析";
  if (description && /[\u4e00-\u9fff]/.test(description)) {
    const first = description.split(/[。！？\n]/)[0].trim();
    if (first.length >= 3 && first.length <= 22) return first;
  }
  return name;
}

export function friendlyToolDescription(name: string, description?: string): string {
  const exact = TOOL_LABELS[name];
  if (description && /[\u4e00-\u9fff]/.test(description)) return description;
  if (exact) return exact[1];
  return description || `调用「${friendlyToolName(name)}」获取外部数据并加入当前研究项目。`;
}

export function friendlyFieldLabel(key: string, schema: Record<string, unknown> = {}): string {
  if (FIELD_LABELS[key]) return FIELD_LABELS[key];
  if (typeof schema.title === "string" && /[\u4e00-\u9fff]/.test(schema.title)) {
    return schema.title;
  }
  return key.replace(/_/g, " ");
}

function fmtNum(val: unknown): string {
  if (val == null || val === "") return "—";
  const n = Number(val);
  if (!Number.isFinite(n)) return String(val);
  return n.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function fmtPct(val: unknown): string {
  if (val == null || val === "") return "—";
  const n = Number(val);
  if (!Number.isFinite(n)) return String(val);
  const sign = n > 0 ? "+" : "";
  return `${sign}${(n * 100).toFixed(1)}%`;
}

export function CrossPlatformCompareTable({
  sources,
}: {
  sources: Array<Record<string, unknown>>;
}) {
  const rows = React.useMemo(() => {
    const out: Array<{
      month: string;
      platform: string;
      kindLabel: string;
      scope: string;
      units: string;
      unitsMom: string;
      posts: string;
      postsMom: string;
    }> = [];

    for (const src of sources) {
      const input = (src.input ?? {}) as Record<string, unknown>;
      const filters = Array.isArray(input.filters)
        ? (input.filters as Array<Record<string, unknown>>)
        : [];
      const scope = String(filters[0]?.value ?? input.query ?? "");
      const plat = platformLabel(String(src.platform ?? ""));
      const data = (src.data ?? {}) as Record<string, unknown>;

      if (src.kind === "monthly" && Array.isArray(data.points)) {
        for (const p of data.points as Array<Record<string, unknown>>) {
          out.push({
            month: String(p.month ?? ""),
            platform: plat,
            kindLabel: "月度销量",
            scope,
            units: fmtNum(p.units),
            unitsMom: fmtPct(p.units_mom),
            posts: "—",
            postsMom: "—",
          });
        }
      } else if (src.kind === "social" && Array.isArray(data.months)) {
        for (const m of data.months as Array<Record<string, unknown>>) {
          out.push({
            month: String(m.month ?? ""),
            platform: plat,
            kindLabel: "社媒讨论",
            scope,
            units: "—",
            unitsMom: "—",
            posts: fmtNum(m.posts),
            postsMom: fmtPct(m.posts_mom),
          });
        }
      }
    }
    return out.sort((a, b) => b.month.localeCompare(a.month));
  }, [sources]);

  const distinctPlatforms = new Set(rows.map((r) => r.platform));
  if (rows.length === 0 || distinctPlatforms.size < 2) return null;

  return (
    <div className="border-b border-border-subtle pb-6">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-foreground">跨平台月度对比</h3>
        <span className="text-xs text-muted-foreground">
          自动汇总本项目内多个已采集平台的月度销量与社媒发帖月份
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              <th className="py-2 pr-4 text-left font-medium whitespace-nowrap">月份</th>
              <th className="py-2 px-3 text-left font-medium whitespace-nowrap">平台</th>
              <th className="py-2 px-3 text-left font-medium whitespace-nowrap">数据维度</th>
              <th className="py-2 px-3 text-left font-medium whitespace-nowrap">范围</th>
              <th className="py-2 px-3 text-right font-medium whitespace-nowrap">销量</th>
              <th className="py-2 px-3 text-right font-medium whitespace-nowrap">销量环比</th>
              <th className="py-2 px-3 text-right font-medium whitespace-nowrap">样本帖子</th>
              <th className="py-2 pl-3 text-right font-medium whitespace-nowrap">样本环比</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-subtle">
            {rows.map((r, i) => (
              <tr key={`${r.month}-${r.platform}-${r.kindLabel}-${i}`} className="hover:bg-surface-hover/40">
                <td className="py-2 pr-4 font-mono text-foreground whitespace-nowrap">{r.month}</td>
                <td className="py-2 px-3 text-foreground whitespace-nowrap">{r.platform}</td>
                <td className="py-2 px-3 text-muted-foreground whitespace-nowrap">{r.kindLabel}</td>
                <td className="py-2 px-3 text-foreground-secondary">{r.scope || "—"}</td>
                <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">{r.units}</td>
                <td className="py-2 px-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                  {r.unitsMom}
                </td>
                <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">{r.posts}</td>
                <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                  {r.postsMom}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface ResearchSourceDataViewProps {
  source: Record<string, unknown>;
  taskRequest?: Record<string, unknown>;
  onSelectCategory: (platform: PlatformKey, field: string, value: string) => void;
  onInspectProduct: (platform: PlatformKey, productId: string) => void;
  onInspectReviews?: (platform: PlatformKey, productId: string) => void;
}

export function ResearchSourceDataView({
  source,
  taskRequest,
  onSelectCategory,
  onInspectProduct,
  onInspectReviews,
}: ResearchSourceDataViewProps) {
  const [postsOpen, setPostsOpen] = React.useState(false);
  const kind = String(source.kind ?? "");
  const plat = String(source.platform ?? "") as PlatformKey;
  const data = source.data as Record<string, unknown> | unknown[] | undefined;

  if (!data) return null;

  if (kind === "mcp") {
    const hasContent = Array.isArray(data)
      ? data.length > 0
      : typeof data === "object" && Object.keys(data).length > 0;
    if (!hasContent) return null;
    // 若返回的是结构化商品/帖子条目数组（如 Apify 自动拉取的 dataset_items），渲染为清晰卡片列表
    const itemList =
      Array.isArray(data) && data.every((x) => x && typeof x === "object" && !Array.isArray(x))
        ? (data as Array<Record<string, unknown>>)
        : !Array.isArray(data) &&
            Array.isArray((data as Record<string, unknown>).items) &&
            ((data as Record<string, unknown>).items as unknown[]).every(
              (x) => x && typeof x === "object" && !Array.isArray(x),
            )
          ? ((data as Record<string, unknown>).items as Array<Record<string, unknown>>)
          : null;
    if (itemList && itemList.length > 0) {
      return (
        <div className="space-y-2.5">
          <div className="text-xs text-muted-foreground">共返回 {itemList.length} 条记录</div>
          <div className="divide-y divide-border-subtle rounded-lg border border-border-subtle">
            {itemList.slice(0, 50).map((row, idx) => {
              const rTitle = String(
                row.title ?? row.name ?? row.desc ?? row.text ?? row.shortTitle ?? `条目 ${idx + 1}`,
              ).trim();
              const rPrice = row.price ?? row.salePrice ?? row.cnyPrice ?? row.priceCny;
              const rShop = row.shopName ?? row.shop ?? row.seller ?? row.author ?? row.nickname;
              const rUrl = typeof row.url === "string" && /^https?:\/\//i.test(row.url) ? row.url : "";
              const rBrand = row.brand;
              const extraEntries = Object.entries(row)
                .filter(
                  ([k, v]) =>
                    ![
                      "title",
                      "name",
                      "desc",
                      "text",
                      "shortTitle",
                      "price",
                      "salePrice",
                      "cnyPrice",
                      "priceCny",
                      "shopName",
                      "shop",
                      "seller",
                      "author",
                      "nickname",
                      "url",
                      "brand",
                    ].includes(k) &&
                    v != null &&
                    v !== "" &&
                    typeof v !== "object",
                )
                .slice(0, 6);
              return (
                <div key={idx} className="space-y-1.5 px-3.5 py-2.5 text-xs">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="font-medium text-foreground">{rTitle}</div>
                    <div className="flex items-center gap-2 shrink-0">
                      {rPrice != null && rPrice !== "" && (
                        <span className="font-semibold tabular-nums text-foreground">
                          ¥{String(rPrice)}
                        </span>
                      )}
                      {rUrl && (
                        <a
                          href={rUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-muted-foreground underline hover:text-foreground"
                        >
                          查看原文 ↗
                        </a>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
                    {rBrand != null && String(rBrand).trim() !== "" && (
                      <span>品牌：{String(rBrand)}</span>
                    )}
                    {rShop != null && String(rShop).trim() !== "" && (
                      <span>来源/作者：{String(rShop)}</span>
                    )}
                    {extraEntries.map(([k, v]) => (
                      <span key={k}>
                        {FIELD_LABELS[k] || k}：{String(v).slice(0, 40)}
                      </span>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      );
    }
    return (
      <pre className="max-h-80 overflow-auto rounded-lg border border-border-subtle bg-surface-subtle/60 p-3 font-mono text-xs leading-relaxed text-foreground">
        {Array.isArray(data)
          ? data.map((x) => (typeof x === "string" ? x : JSON.stringify(x, null, 2))).join("\n\n")
          : JSON.stringify(data, null, 2)}
      </pre>
    );
  }

  if (kind === "monthly" && !Array.isArray(data) && Array.isArray(data.points) && data.points.length) {
    const points = data.points as Array<Record<string, unknown>>;
    const peak = data.peak as Record<string, unknown> | undefined;
    const low = data.low as Record<string, unknown> | undefined;
    return (
      <div className="space-y-2.5">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
                <th className="py-2 pr-4 text-left font-medium">月份</th>
                <th className="py-2 px-3 text-right font-medium">销量</th>
                <th className="py-2 px-3 text-right font-medium">销售额</th>
                <th className="py-2 px-3 text-right font-medium">平均成交价</th>
                <th className="py-2 px-3 text-right font-medium">销量环比</th>
                <th className="py-2 pl-3 text-right font-medium">销售额环比</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {points.map((row, idx) => {
                const aspVal =
                  row.asp != null
                    ? `¥${fmtNum(row.asp)}`
                    : Number(row.units) > 0 && row.gmv != null
                      ? `¥${fmtNum(Number(row.gmv) / Number(row.units))}`
                      : "—";
                return (
                  <tr key={idx} className="hover:bg-surface-hover/40">
                    <td className="py-2 pr-4 font-mono text-foreground whitespace-nowrap">{String(row.month ?? "")}</td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {fmtNum(row.units)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {fmtNum(row.gmv)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {aspVal}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                      {fmtPct(row.units_mom)}
                    </td>
                    <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                      {fmtPct(row.gmv_mom)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {peak && low && (
          <p className="text-xs text-muted-foreground">
            样本销量最高月 {String(peak.month)}，最低月 {String(low.month)}
          </p>
        )}
      </div>
    );
  }

  if (kind === "social" && !Array.isArray(data) && Number(data.sample_posts) > 0) {
    const months = Array.isArray(data.months) ? (data.months as Array<Record<string, unknown>>) : [];
    const terms = Array.isArray(data.terms) ? (data.terms as Array<Record<string, unknown>>) : [];
    const posts = Array.isArray(data.posts) ? (data.posts as Array<Record<string, unknown>>) : [];
    const hasAnyCommentText = posts.some(
      (p) => Array.isArray(p.comment_items) && p.comment_items.length > 0,
    );

    return (
      <div className="space-y-4">
        <p className="text-xs text-muted-foreground">
          搜索样本 {fmtNum(data.sample_posts)} 条，其中 {fmtNum(data.undated_posts)} 条无发布日期。
        </p>

        {months.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2 pr-4 text-left font-medium">发布月份</th>
                  <th className="py-2 px-3 text-right font-medium">样本帖子</th>
                  <th className="py-2 px-3 text-right font-medium">样本量环比</th>
                  <th className="py-2 px-3 text-right font-medium">评论量</th>
                  <th className="py-2 pl-3 text-right font-medium">有评论数据的帖子</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {months.map((row, idx) => (
                  <tr key={idx}>
                    <td className="py-2 pr-4 font-mono text-foreground">{String(row.month ?? "")}</td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground">
                      {fmtNum(row.posts)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground-secondary">
                      {fmtPct(row.posts_mom)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground">
                      {fmtNum(row.comment_total)}
                    </td>
                    <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary">
                      {fmtNum(row.posts_with_comments_metric)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {terms.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2 pr-4 text-left font-medium">月份</th>
                  <th className="py-2 px-3 text-left font-medium">话题词</th>
                  <th className="py-2 px-3 text-right font-medium">提及帖子</th>
                  <th className="py-2 pl-3 text-right font-medium">环比</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {terms.map((row, idx) => (
                  <tr key={idx}>
                    <td className="py-2 pr-4 font-mono text-foreground">{String(row.month ?? "")}</td>
                    <td className="py-2 px-3 text-foreground">{String(row.term ?? "")}</td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground">
                      {fmtNum(row.count)}
                    </td>
                    <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary">
                      {fmtPct(row.mom)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {posts.length > 0 && (
          <div>
            <button
              type="button"
              onClick={() => setPostsOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground hover:opacity-80 cursor-pointer"
            >
              {postsOpen ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
              {hasAnyCommentText
                ? `查看帖子与对应评论样本（${posts.length} 条）`
                : `查看帖子样本（${posts.length} 条）`}
            </button>

            {postsOpen && (
              <div className="mt-2.5 overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
                      <th className="py-2 pr-4 text-left font-medium">帖子内容与对应评论</th>
                      <th className="py-2 px-3 text-left font-medium">作者</th>
                      <th className="py-2 px-3 text-left font-medium">发布月份</th>
                      <th className="py-2 px-3 text-right font-medium">点赞</th>
                      <th className="py-2 px-3 text-right font-medium">收藏</th>
                      <th className="py-2 pl-3 text-right font-medium">评论</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {posts.map((post, idx) => {
                      const title = String(post.title ?? "");
                      const text = String(post.text ?? "");
                      const author = String(post.author ?? "").trim();
                      const postUrl =
                        typeof post.url === "string" && /^https?:\/\//i.test(post.url)
                          ? post.url
                          : "";
                      const comments = Array.isArray(post.comment_items)
                        ? (post.comment_items as Array<Record<string, unknown>>)
                        : [];
                      return (
                        <tr key={idx} className="align-top">
                          <td className="py-2.5 pr-4 space-y-1.5">
                            <div className="flex items-start gap-1.5">
                              <span className="shrink-0 rounded bg-surface-subtle px-1.5 py-0.5 text-[12.5px] font-medium text-muted-foreground">
                                帖子
                              </span>
                              {postUrl ? (
                                <a
                                  href={postUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="font-medium text-foreground hover:underline"
                                >
                                  {title || text || "（无标题帖子）"} ↗
                                </a>
                              ) : (
                                <span className="font-medium text-foreground">
                                  {title || text || "（无标题帖子）"}
                                </span>
                              )}
                            </div>
                            {title && text && text !== title && (
                              <p className="text-foreground-secondary leading-relaxed">
                                {text.length > 220 ? `${text.slice(0, 220)}…` : text}
                              </p>
                            )}
                            {comments.length > 0 && (
                              <div className="space-y-1 border-l-2 border-border-subtle pl-2.5">
                                {comments.map((c, ci) => (
                                  <div key={ci} className="text-xs text-foreground-secondary">
                                    <span className="mr-1.5 rounded bg-surface-subtle px-1 py-0.5 text-[12.5px] text-muted-foreground">
                                      评论
                                    </span>
                                    {c.author ? `${String(c.author)}：` : ""}
                                    {String(c.text ?? "")}
                                  </div>
                                ))}
                              </div>
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                            {author || "—"}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-muted-foreground whitespace-nowrap">
                            {String(post.month || "—")}
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                            {fmtNum(post.likes)}
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                            {fmtNum(post.saves)}
                          </td>
                          <td className="py-2.5 pl-3 text-right tabular-nums text-foreground whitespace-nowrap">
                            {fmtNum(post.comments)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  if (kind === "categories" && Array.isArray(data) && data.length > 0) {
    const reqInput = (
      (taskRequest?.input ?? source.input ?? {}) as Record<string, unknown>
    );
    const fieldName = String(reqInput.field ?? "category_l3");
    const fieldLabel = ENUM_LABELS[fieldName] || "类目";
    const entries: Array<{ value: string; rows?: unknown }> = [];
    for (const row of data as Array<Record<string, unknown>>) {
      const v = row.value ?? row.raw_value ?? row.name ?? row.label ?? row[fieldName];
      if (typeof v === "string") entries.push({ value: v, rows: row.rows });
    }
    if (entries.length === 0) return null;
    const hasRowCounts = entries.some((e) => e.rows != null && e.rows !== "");
    return (
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
              <th className="py-2 pr-4 text-left font-medium">
                {fieldLabel}名称（点击右侧按钮自动填入并切换至「{fieldLabel}」）
              </th>
              {hasRowCounts && (
                <th className="py-2 px-3 text-right font-medium">平台记录规模</th>
              )}
              <th className="py-2 pl-4 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-subtle">
            {entries.map((entry, idx) => (
              <tr key={idx} className="hover:bg-surface-hover/40">
                <td className="py-2 pr-4 text-foreground">{entry.value}</td>
                {hasRowCounts && (
                  <td className="py-2 px-3 text-right tabular-nums text-muted-foreground whitespace-nowrap">
                    {fmtNum(entry.rows)}
                  </td>
                )}
                <td className="py-2 pl-4 text-right whitespace-nowrap">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onSelectCategory(plat, fieldName, entry.value)}
                  >
                    选用此类目
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (kind === "ranking" && !Array.isArray(data) && Array.isArray(data.items) && data.items.length) {
    const items = data.items as Array<Record<string, unknown>>;
    const bands = Array.isArray(data.price_bands)
      ? (data.price_bands as Array<Record<string, unknown>>)
      : [];
    const hasTitle = items.some((r) => Boolean(r.title || r.brand || r.shop_name));
    return (
      <div className="space-y-4">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
                <th className="py-2 pr-4 text-left font-medium">商品 ID</th>
                {hasTitle && <th className="py-2 px-3 text-left font-medium">商品名称 / 品牌</th>}
                <th className="py-2 px-3 text-right font-medium">销量</th>
                <th className="py-2 px-3 text-right font-medium">销售额</th>
                <th className="py-2 px-3 text-right font-medium">平均成交价</th>
                <th className="py-2 pl-3 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {items.map((row, idx) => {
                const avgPrice =
                  Number(row.units) > 0 && row.gmv != null
                    ? `¥${fmtNum(Number(row.gmv) / Number(row.units))}`
                    : "—";
                const pid = String(row.product_id ?? "");
                const titleText = String(row.title ?? row.brand ?? row.shop_name ?? "");
                return (
                  <tr key={idx} className="hover:bg-surface-hover/40">
                    <td className="py-2 pr-4 font-mono text-foreground whitespace-nowrap">{pid}</td>
                    {hasTitle && (
                      <td className="py-2 px-3 text-foreground">{titleText || "—"}</td>
                    )}
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {fmtNum(row.units)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {fmtNum(row.gmv)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-foreground whitespace-nowrap">
                      {avgPrice}
                    </td>
                    <td className="py-2 pl-3 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => onInspectProduct(plat, pid)}
                        >
                          查商品属性
                        </Button>
                        {onInspectReviews && QUERY_PLATFORMS.reviews.includes(plat) && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onInspectReviews(plat, pid)}
                          >
                            查买家评价
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {bands.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
              价格带按榜单商品的销售额除以销量划分。
            </p>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    <th className="py-2 pr-4 text-left font-medium">平均成交价区间</th>
                    <th className="py-2 px-3 text-right font-medium">商品数</th>
                    <th className="py-2 pl-3 text-right font-medium">榜单样本占比</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {bands.map((b, idx) => (
                    <tr key={idx}>
                      <td className="py-2 pr-4 text-foreground">{String(b.band ?? "")}</td>
                      <td className="py-2 px-3 text-right tabular-nums text-foreground">
                        {fmtNum(b.products)}
                      </td>
                      <td className="py-2 pl-3 text-right tabular-nums text-foreground-secondary">
                        {fmtPct(b.share)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    );
  }

  if (kind === "detail" && !Array.isArray(data) && Object.keys(data).length > 0) {
    const d = data as Record<string, unknown>;
    const title = String(d.title ?? "").trim();
    const picUrl = typeof d.pic_url === "string" && d.pic_url.trim() ? d.pic_url.trim() : "";
    const detailUrl =
      typeof d.detail_url === "string" && /^https?:\/\//i.test(d.detail_url.trim())
        ? d.detail_url.trim()
        : "";
    const price = d.price != null && d.price !== "" ? `¥${String(d.price)}` : null;
    const promoPrice =
      d.promotion_price != null &&
      d.promotion_price !== "" &&
      String(d.promotion_price) !== String(d.price)
        ? `¥${String(d.promotion_price)}`
        : null;
    const origPrice =
      d.original_price != null &&
      d.original_price !== "" &&
      String(d.original_price) !== String(d.price)
        ? `¥${String(d.original_price)}`
        : null;

    const metaItems: Array<{ label: string; value: string }> = [];
    if (d.brand) metaItems.push({ label: "品牌", value: String(d.brand) });
    if (d.shop_name) metaItems.push({ label: "店铺", value: String(d.shop_name) });
    if (d.num_iid || d.product_id) {
      metaItems.push({ label: "商品 ID", value: String(d.product_id ?? d.num_iid) });
    }
    if (d.stock != null && d.stock !== "") {
      metaItems.push({ label: "参考库存", value: String(d.stock) });
    }
    if (d.sales != null && d.sales !== "") {
      metaItems.push({ label: "参考销量", value: fmtNum(d.sales) });
    }
    if (d.good_ratio != null && d.good_ratio !== "") {
      metaItems.push({ label: "好评率", value: String(d.good_ratio) });
    }
    if (d.comment_count != null && d.comment_count !== "") {
      metaItems.push({ label: "评价数", value: fmtNum(d.comment_count) });
    }
    if (d.delivery_from) {
      metaItems.push({ label: "发货地", value: String(d.delivery_from) });
    }

    // 归一化规格属性（支持 [{name, value}]、[{"品牌": "得力"}] 或 {k: v}）
    const propPairs: Array<{ name: string; value: string }> = [];
    for (const rawProps of [d.props, d.properties, d.attributes]) {
      if (Array.isArray(rawProps)) {
        for (const item of rawProps) {
          if (item && typeof item === "object") {
            const rec = item as Record<string, unknown>;
            if ("name" in rec || "key" in rec || "label" in rec) {
              const name = String(rec.name ?? rec.key ?? rec.label ?? "").trim();
              const val = String(rec.value ?? rec.val ?? "").trim();
              if (name && val) propPairs.push({ name, value: val });
            } else {
              for (const [k, v] of Object.entries(rec)) {
                if (v != null && String(v).trim()) {
                  propPairs.push({ name: k, value: String(v).trim() });
                }
              }
            }
          }
        }
      } else if (rawProps && typeof rawProps === "object") {
        for (const [k, v] of Object.entries(rawProps as Record<string, unknown>)) {
          if (v != null && String(v).trim()) {
            propPairs.push({ name: k, value: String(v).trim() });
          }
        }
      }
    }

    const skuItems = Array.isArray(d.skus)
      ? (d.skus as Array<Record<string, unknown>>).filter(
          (s) => s && typeof s === "object",
        )
      : [];

    const sellingPoints = String(d.selling_points ?? d.highlights ?? "").trim();
    const desc = String(d.desc ?? "").trim();

    return (
      <div className="space-y-4">
        <div className="flex flex-col gap-4 rounded-xl border border-border-subtle bg-surface-subtle/35 p-4 sm:flex-row">
          {picUrl && (
            <img
              src={picUrl}
              alt={title || "商品主图"}
              className="h-24 w-24 shrink-0 rounded-lg border border-border-subtle bg-surface object-cover"
              referrerPolicy="no-referrer"
            />
          )}
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h4 className="text-sm font-semibold leading-snug text-foreground">
                {title || "（未返回商品标题）"}
              </h4>
              {detailUrl && (
                <a
                  href={detailUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="shrink-0 rounded-md border border-border bg-surface px-2.5 py-1 text-xs text-foreground hover:bg-surface-hover"
                >
                  打开原商品页 ↗
                </a>
              )}
            </div>
            {(price || promoPrice || origPrice) && (
              <div className="flex flex-wrap items-baseline gap-3">
                {price && (
                  <span className="text-base font-semibold tabular-nums text-foreground">
                    {price}
                  </span>
                )}
                {promoPrice && (
                  <span className="text-xs text-muted-foreground">
                    促销参考价 {promoPrice}
                  </span>
                )}
                {origPrice && (
                  <span className="text-xs text-muted-foreground line-through">
                    原价 {origPrice}
                  </span>
                )}
              </div>
            )}
            {metaItems.length > 0 && (
              <div className="flex flex-wrap gap-x-5 gap-y-1.5 pt-1 text-xs">
                {metaItems.map((m) => (
                  <div key={m.label} className="inline-flex items-center gap-1.5">
                    <span className="text-muted-foreground">{m.label}：</span>
                    <span className="font-medium text-foreground">{m.value}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {sellingPoints && (
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5 space-y-1">
            <div className="text-xs font-medium text-muted-foreground">核心卖点</div>
            <p className="text-xs leading-relaxed text-foreground">{sellingPoints}</p>
          </div>
        )}

        {propPairs.length > 0 && (
          <div className="space-y-2">
            <div className="text-xs font-medium text-muted-foreground">
              商品规格参数（{propPairs.length} 项）
            </div>
            <div className="overflow-x-auto rounded-lg border border-border-subtle">
              <table className="w-full border-collapse text-xs">
                <tbody className="divide-y divide-border-subtle">
                  {propPairs.map((p, idx) => (
                    <tr key={`${p.name}-${idx}`} className="hover:bg-surface-hover/30">
                      <td className="w-36 whitespace-nowrap bg-surface-subtle/40 px-3 py-2 font-medium text-muted-foreground">
                        {p.name}
                      </td>
                      <td className="px-3 py-2 text-foreground">{p.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {skuItems.length > 0 && (
          <div className="space-y-2">
            <div className="text-xs font-medium text-muted-foreground">
              可选款式规格（共 {skuItems.length} 款{skuItems.length > 15 ? "，展示前 15 款" : ""}）
            </div>
            <div className="overflow-x-auto rounded-lg border border-border-subtle">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-border bg-surface-subtle/40 text-muted-foreground whitespace-nowrap">
                    <th className="px-3 py-2 text-left font-medium">款式规格</th>
                    <th className="px-3 py-2 text-right font-medium">售价</th>
                    <th className="px-3 py-2 text-right font-medium">库存</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {skuItems.slice(0, 15).map((sku, si) => {
                    const label = String(
                      sku.props_names ?? sku.properties_name ?? sku.name ?? sku.skuid ?? sku.sku_id ?? `款式 ${si + 1}`,
                    );
                    const sPrice = sku.sale_price ?? sku.price;
                    const sStock = sku.stock ?? sku.quantity;
                    return (
                      <tr key={si} className="hover:bg-surface-hover/30">
                        <td className="px-3 py-2 text-foreground">{label}</td>
                        <td className="px-3 py-2 text-right tabular-nums text-foreground whitespace-nowrap">
                          {sPrice != null && sPrice !== "" ? `¥${String(sPrice)}` : "—"}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-muted-foreground whitespace-nowrap">
                          {sStock != null && sStock !== "" ? String(sStock) : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {desc && (
          <div className="rounded-lg border border-border-subtle bg-surface px-3.5 py-2.5 space-y-1">
            <div className="text-xs font-medium text-muted-foreground">商品描述</div>
            <p className="text-xs leading-relaxed text-foreground-secondary">{desc}</p>
          </div>
        )}
      </div>
    );
  }

  if (kind === "reviews" && Array.isArray(data) && data.length > 0) {
    const reviews = data as Array<Record<string, unknown>>;
    const hasSpec = reviews.some((r) => Boolean(r.spec));
    const hasDate = reviews.some((r) => Boolean(r.date));
    return (
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-border text-muted-foreground whitespace-nowrap">
              <th className="py-2 pr-4 text-left font-medium">评价内容</th>
              {hasSpec && <th className="py-2 px-3 text-left font-medium">购买规格</th>}
              {hasDate && <th className="py-2 px-3 text-left font-medium">评价时间</th>}
              <th className="py-2 pl-3 text-right font-medium">评分</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-subtle">
            {reviews.map((r, idx) => (
              <tr key={idx} className="align-top">
                <td className="py-2.5 pr-4 space-y-1 text-foreground">
                  <div>
                    {r.author ? (
                      <span className="mr-1.5 text-muted-foreground">{String(r.author)}：</span>
                    ) : null}
                    {String(r.text ?? "")}
                  </div>
                  {r.append ? (
                    <div className="border-l-2 border-border-subtle pl-2 text-foreground-secondary">
                      追评：{String(r.append)}
                    </div>
                  ) : null}
                </td>
                {hasSpec && (
                  <td className="py-2.5 px-3 text-muted-foreground">
                    {String(r.spec ?? "—")}
                  </td>
                )}
                {hasDate && (
                  <td className="py-2.5 px-3 font-mono text-muted-foreground whitespace-nowrap">
                    {String(r.date ?? "—")}
                  </td>
                )}
                <td className="py-2.5 pl-3 text-right tabular-nums text-foreground-secondary whitespace-nowrap">
                  {fmtNum(r.rating)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return null;
}
