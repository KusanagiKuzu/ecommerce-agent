import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Download, FilePlus2, History, Sparkles, Trash2, Wand2 } from "lucide-react";
import {
  aiWorkspaceApi,
  type CopyDraftResult,
  type CopyQualityScoreObject,
} from "@/api/aiWorkspace";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const PLATFORMS = ["通用", "天猫", "京东", "抖音", "小红书"];
const EMPTY_HISTORY: CopyDraftResult[] = [];

const SAMPLE_BRIEF = {
  platform: "天猫",
  keywords: "无雾加湿器 卧室静音 婴儿孕妇可用 大容量 上加水",
  product: `商品名称：冷蒸发无雾静音加湿器 H300
核心规格：
- 加湿方式：冷蒸发无雾加湿，无白粉不打湿地板/桌面，适合木地板与卧室空调房
- 加湿量：300mL/h，适用面积 20–35㎡
- 水箱容量：4L 上加水可拆洗水箱，加满一次最长持续加湿约 13 小时
- 运行噪音：睡眠档实测 24dB 低噪运行，无明显流水声
- 滤芯配置：可水洗抗菌蒸发滤网，支持自然风干防发霉
- 便捷功能：智能恒湿（45%–65% RH 可调）、缺水自动断电保护、息屏睡眠模式
- 材质与尺寸：食品接触级 ABS 机身，尺寸 210×210×320mm，重 1.8kg
- 适用人群：母婴家庭、鼻炎敏感人群、北方暖气房与空调房办公/卧室用户
- 售后保障：整机 1 年质保，7 天无理由退换`,
};

function parseScoreSummary(draft: CopyDraftResult | null) {
  if (!draft) {
    return {
      score: null as number | null,
      grade: null as string | null,
      coverageRate: null as number | null,
      dimensions: [] as Array<{ key: string; label: string; score: number }>,
      suggestions: [] as string[],
      bannedHits: [] as string[],
    };
  }
  const rawScore = draft.quality_score;
  let score: number | null = null;
  let grade: string | null = null;
  let dimensions: Array<{ key: string; label: string; score: number }> = [];
  let suggestions: string[] = Array.isArray(draft.suggestions) ? [...draft.suggestions] : [];
  let bannedHits: string[] = [];

  if (typeof rawScore === "number" && Number.isFinite(rawScore)) {
    score = rawScore;
  } else if (rawScore && typeof rawScore === "object") {
    const obj = rawScore as CopyQualityScoreObject;
    const n = obj.overall_score ?? obj.total_score;
    if (typeof n === "number" && Number.isFinite(n)) score = n;
    if (typeof obj.grade === "string" && obj.grade) grade = obj.grade;
    if (Array.isArray(obj.dimensions)) dimensions = obj.dimensions;
    if (Array.isArray(obj.suggestions) && obj.suggestions.length > 0) {
      suggestions = obj.suggestions;
    }
    if (Array.isArray(obj.banned_hits)) bannedHits = obj.banned_hits;
  } else if (typeof draft.score === "number" && Number.isFinite(draft.score)) {
    score = draft.score;
  }

  const cov = draft.keyword_coverage?.coverage_rate;
  const coverageRate = typeof cov === "number" && Number.isFinite(cov) ? cov : null;

  return { score, grade, coverageRate, dimensions, suggestions, bannedHits };
}

export function CopyPage() {
  const qc = useQueryClient();
  const [activeDraftId, setActiveDraftId] = React.useState<number | null>(null);
  const [product, setProduct] = React.useState("");
  const [keywords, setKeywords] = React.useState("");
  const [platform, setPlatform] = React.useState("通用");

  const [title, setTitle] = React.useState("");
  const [bullets, setBullets] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [searchTerms, setSearchTerms] = React.useState("");
  const [quality, setQuality] = React.useState<CopyDraftResult | null>(null);
  const [copied, setCopied] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const historyQuery = useQuery({
    queryKey: ["copy-history"],
    queryFn: aiWorkspaceApi.listCopyHistory,
  });

  const historyList = historyQuery.data ?? EMPTY_HISTORY;

  const applyDraftToEditor = React.useCallback((res: CopyDraftResult) => {
    setErrorMsg(null);
    if (res.id != null) setActiveDraftId(res.id);
    if (res.platform && PLATFORMS.includes(res.platform)) setPlatform(res.platform);
    if (typeof res.keywords === "string") setKeywords(res.keywords);
    if (typeof res.product === "string") setProduct(res.product);
    setTitle(res.title || "");
    setBullets(
      Array.isArray(res.bullets)
        ? res.bullets.join("\n")
        : String(res.bullets || ""),
    );
    setDescription(res.description || "");
    setSearchTerms(
      Array.isArray(res.search_terms)
        ? res.search_terms.join(" ")
        : String(res.search_terms || ""),
    );
    setQuality(res);
  }, []);

  const handleResetBlank = () => {
    setActiveDraftId(null);
    setProduct("");
    setKeywords("");
    setTitle("");
    setBullets("");
    setDescription("");
    setSearchTerms("");
    setQuality(null);
    setErrorMsg(null);
  };

  const handleFillSample = () => {
    setActiveDraftId(null);
    setPlatform(SAMPLE_BRIEF.platform);
    setKeywords(SAMPLE_BRIEF.keywords);
    setProduct(SAMPLE_BRIEF.product);
    setErrorMsg(null);
  };

  const generateMutation = useMutation({
    mutationFn: () =>
      aiWorkspaceApi.generateCopy({
        product: product.trim(),
        keywords: keywords.trim(),
        platform,
      }),
    onSuccess: (res) => {
      applyDraftToEditor(res);
      qc.invalidateQueries({ queryKey: ["copy-history"] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "文案生成失败");
    },
  });

  const deleteHistoryMutation = useMutation({
    mutationFn: (draftId: number) => aiWorkspaceApi.deleteCopyHistory(draftId),
    onSuccess: (_, draftId) => {
      if (activeDraftId === draftId) {
        setActiveDraftId(null);
      }
      qc.invalidateQueries({ queryKey: ["copy-history"] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "删除历史记录失败");
    },
  });

  const hasDraft = Boolean(title || bullets || description || searchTerms);
  const parsedQuality = React.useMemo(() => parseScoreSummary(quality), [quality]);

  const composeText = () =>
    [
      title ? `【标题】\n${title}` : "",
      bullets ? `【核心卖点】\n${bullets}` : "",
      description ? `【详情正文】\n${description}` : "",
      searchTerms ? `【推荐搜索词 / 标签】\n${searchTerms}` : "",
    ]
      .filter(Boolean)
      .join("\n\n");

  const handleCopy = async () => {
    await navigator.clipboard.writeText(composeText());
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleExportTxt = () => {
    const blob = new Blob([composeText()], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `product-copy-${platform}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <AppShell
      title="商品文案"
      status={statusQuery.data}
      headerRight={
        <>
          <Button variant="ghost" size="sm" onClick={handleResetBlank}>
            <FilePlus2 className="h-3.5 w-3.5" />
            新建空白
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!hasDraft}
            onClick={handleCopy}
          >
            {copied ? (
              <Check className="h-3.5 w-3.5 text-success" />
            ) : (
              <Copy className="h-3.5 w-3.5" />
            )}
            {copied ? "已复制" : "复制草稿"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!hasDraft}
            onClick={handleExportTxt}
          >
            <Download className="h-3.5 w-3.5" />
            导出 TXT
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-1 gap-7 xl:grid-cols-[240px_380px_minmax(0,1fr)] xl:gap-8">
        {/* Column 1: Copy Generation History Rail */}
        <aside className="border-b border-border-subtle pb-5 xl:border-r xl:border-b-0 xl:pr-5 xl:pb-0">
          <div className="mb-3 flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <History className="h-3.5 w-3.5" />
              生成历史（{historyList.length}）
            </span>
          </div>
          <div className="max-h-[calc(100vh-190px)] space-y-1 overflow-y-auto pr-0.5">
            {historyQuery.isLoading ? (
              <div className="py-8 text-xs text-muted-foreground">正在加载历史记录…</div>
            ) : historyList.length === 0 ? (
              <div className="py-8 text-xs leading-relaxed text-muted-foreground">
                暂无历史记录。生成商品文案后会自动保存，方便随时回看、复用和导出。
              </div>
            ) : (
              historyList.map((item) => {
                const itemScore = parseScoreSummary(item);
                const isActive = activeDraftId != null && activeDraftId === item.id;
                const displayTitle =
                  (item.title || "").trim() || (item.keywords || "").trim() || "未命名文案";
                return (
                  <div
                    key={item.id ?? `${item.created_at}-${displayTitle}`}
                    onClick={() => applyDraftToEditor(item)}
                    className={cn(
                      "group rounded-lg border px-2.5 py-2 text-xs transition-colors cursor-pointer",
                      isActive
                        ? "border-border-strong bg-surface-subtle text-foreground"
                        : "border-transparent hover:border-border-subtle hover:bg-surface-hover/60 text-foreground-secondary",
                    )}
                  >
                    <div className="flex items-start justify-between gap-1.5">
                      <span className="line-clamp-2 font-medium leading-snug text-foreground">
                        {displayTitle}
                      </span>
                      {item.id != null && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            deleteHistoryMutation.mutate(item.id!);
                          }}
                          className="shrink-0 rounded p-0.5 text-muted-foreground opacity-0 transition-opacity hover:text-danger group-hover:opacity-100 cursor-pointer"
                          title="删除记录"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                    <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-muted-foreground tabular-nums">
                      <div className="flex items-center gap-1.5">
                        <span className="rounded bg-surface px-1.5 py-0.5 border border-border-subtle text-foreground-secondary">
                          {item.platform || "通用"}
                        </span>
                        {itemScore.score != null && (
                          <span className="font-medium text-success">
                            {itemScore.score} 分
                          </span>
                        )}
                      </div>
                      {item.created_at && (
                        <span>
                          {new Date(item.created_at).toLocaleString("zh-CN", {
                            month: "2-digit",
                            day: "2-digit",
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Column 2: Input Brief */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            generateMutation.mutate();
          }}
          className="space-y-5"
        >
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-foreground">商品资料与关键词</h2>
              <p className="mt-1 text-xs text-muted-foreground">
                输入可核实的材质、规格与核心卖点，生成适配目标平台的商品文案与质量诊断。
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="shrink-0"
              onClick={handleFillSample}
            >
              <Wand2 className="h-3 w-3" />
              填入示例
            </Button>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground-secondary">
              发布平台
            </label>
            <div className="inline-flex flex-wrap gap-1 rounded-lg bg-surface-subtle p-1">
              {PLATFORMS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setPlatform(p)}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs font-medium transition-colors cursor-pointer",
                    platform === p
                      ? "bg-surface text-foreground shadow-2xs"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {p}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="copy-keywords"
              className="text-xs font-medium text-foreground-secondary"
            >
              目标关键词 *
            </label>
            <input
              id="copy-keywords"
              required
              maxLength={1500}
              value={keywords}
              onChange={(e) => setKeywords(e.target.value)}
              placeholder="多个关键词可用空格或逗号分隔"
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="copy-product"
              className="text-xs font-medium text-foreground-secondary"
            >
              商品资料 *
            </label>
            <textarea
              id="copy-product"
              required
              rows={9}
              maxLength={12000}
              value={product}
              onChange={(e) => setProduct(e.target.value)}
              placeholder="商品名称、尺寸规格、材质工艺、适用人群及可核实的核心卖点…"
              className="w-full rounded-lg border border-border bg-surface p-3 text-sm leading-relaxed outline-none focus:border-foreground"
            />
          </div>

          {errorMsg && (
            <div className="rounded-lg border border-danger-border bg-danger-soft px-3 py-2 text-xs text-danger">
              {errorMsg}
            </div>
          )}

          <Button
            type="submit"
            size="lg"
            className="w-full"
            disabled={generateMutation.isPending || !product.trim() || !keywords.trim()}
          >
            <Sparkles className="h-4 w-4" />
            {generateMutation.isPending ? "正在生成文案与评分…" : "生成文案与评分"}
          </Button>
        </form>

        {/* Column 3: Borderless Editorial Output */}
        <section className="space-y-5 border-t border-border-subtle pt-6 xl:border-l xl:border-t-0 xl:pl-8 xl:pt-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-foreground">
              文案草稿与质量诊断
            </h2>
            {parsedQuality.score != null && (
              <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                <span className="rounded-full border border-success-border bg-success-soft px-2.5 py-0.5 font-semibold text-success">
                  综合评分：{parsedQuality.score} 分
                  {parsedQuality.grade ? `（${parsedQuality.grade} 级）` : ""}
                </span>
                {parsedQuality.coverageRate != null && (
                  <span className="rounded-full border border-border-subtle bg-surface-subtle px-2.5 py-0.5 text-foreground-secondary">
                    关键词覆盖率：{parsedQuality.coverageRate}%
                  </span>
                )}
              </div>
            )}
          </div>

          {parsedQuality.dimensions.length > 0 && (
            <div className="grid grid-cols-2 gap-2 rounded-lg border border-border-subtle bg-surface-subtle/35 p-3 sm:grid-cols-3">
              {parsedQuality.dimensions.map((d) => (
                <div
                  key={d.key}
                  className="flex items-center justify-between rounded-md bg-surface px-2.5 py-1.5 text-xs border border-border-subtle/70"
                >
                  <span className="text-muted-foreground">{d.label}</span>
                  <span className="font-semibold tabular-nums text-foreground">
                    {d.score}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">标题</label>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="生成后显示商品标题"
                className="h-9 w-full rounded-lg border border-border-subtle bg-surface-subtle/40 px-3 text-sm font-medium text-foreground outline-none focus:border-border-strong focus:bg-surface"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                主要卖点
              </label>
              <textarea
                rows={5}
                value={bullets}
                onChange={(e) => setBullets(e.target.value)}
                placeholder="生成后显示核心卖点"
                className="w-full rounded-lg border border-border-subtle bg-surface-subtle/40 p-3 text-sm leading-relaxed text-foreground outline-none focus:border-border-strong focus:bg-surface"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                详情正文
              </label>
              <textarea
                rows={7}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="生成后显示详情正文"
                className="w-full rounded-lg border border-border-subtle bg-surface-subtle/40 p-3 text-sm leading-relaxed text-foreground outline-none focus:border-border-strong focus:bg-surface"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                推荐搜索词 / 话题标签
              </label>
              <input
                value={searchTerms}
                onChange={(e) => setSearchTerms(e.target.value)}
                placeholder="生成后显示搜索词与长尾标签"
                className="h-9 w-full rounded-lg border border-border-subtle bg-surface-subtle/40 px-3 text-sm text-foreground outline-none focus:border-border-strong focus:bg-surface"
              />
            </div>

            {parsedQuality.suggestions.length > 0 && (
              <div className="border-t border-border-subtle pt-4">
                <div className="mb-2 text-xs font-semibold text-foreground">
                  优化建议
                </div>
                <ul className="space-y-1 text-xs text-muted-foreground list-disc pl-4">
                  {parsedQuality.suggestions.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
