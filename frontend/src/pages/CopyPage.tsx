import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Copy, Download, Sparkles } from "lucide-react";
import { aiWorkspaceApi, type CopyDraftResult } from "@/api/aiWorkspace";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const PLATFORMS = ["通用", "天猫", "京东", "抖音", "小红书"];

export function CopyPage() {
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

  const generateMutation = useMutation({
    mutationFn: () =>
      aiWorkspaceApi.generateCopy({
        product: product.trim(),
        keywords: keywords.trim(),
        platform,
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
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
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "文案生成失败");
    },
  });

  const hasDraft = Boolean(title || bullets || description || searchTerms);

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
          <Button
            variant="outline"
            size="sm"
            disabled={!hasDraft}
            onClick={handleCopy}
          >
            {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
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
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[420px_minmax(0,1fr)] lg:gap-10">
        {/* Left: Input Brief */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            generateMutation.mutate();
          }}
          className="space-y-5"
        >
          <div>
            <h2 className="text-sm font-semibold text-foreground">商品资料与关键词</h2>
            <p className="mt-1 text-xs text-muted-foreground">
              输入可核实的材质、规格与核心卖点，生成适配目标平台的商品文案与质量诊断。
            </p>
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

        {/* Right: Borderless Editorial Output */}
        <section className="space-y-5 border-t border-border-subtle pt-6 lg:border-l lg:border-t-0 lg:pl-10 lg:pt-0">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-foreground">
              文案草稿与质量诊断
            </h2>
            {(quality?.quality_score ?? quality?.score) != null && (
              <span className="text-xs font-semibold tabular-nums text-success">
                质量评分：{quality?.quality_score ?? quality?.score} 分
              </span>
            )}
          </div>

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

            {quality?.suggestions && quality.suggestions.length > 0 && (
              <div className="border-t border-border-subtle pt-4">
                <div className="mb-2 text-xs font-semibold text-foreground">
                  优化建议
                </div>
                <ul className="space-y-1 text-xs text-muted-foreground list-disc pl-4">
                  {quality.suggestions.map((s, i) => (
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
