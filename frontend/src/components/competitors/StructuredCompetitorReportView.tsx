import * as React from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Lightbulb,
  Sparkles,
} from "lucide-react";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import { cn } from "@/lib/utils";

interface ReportSection {
  title: string;
  items: string[];
  paragraphs: string[];
}

function parseCompetitorReport(rawText: string): {
  summaryTitle: string;
  summaryLines: string[];
  sections: ReportSection[];
  hasStructured: boolean;
  cleanedRaw: string;
} {
  const cleanedRaw = String(rawText || "")
    .replace(/\r\n/g, "\n")
    .trim();

  if (!cleanedRaw) {
    return {
      summaryTitle: "核心结论",
      summaryLines: [],
      sections: [],
      hasStructured: false,
      cleanedRaw: "",
    };
  }

  const lines = cleanedRaw
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

  const headingRe =
    /^(?:#{1,4}\s*)?(?:[一二三四五六七八九十\d]+[、.．]\s*)?(?:【|\*\*|「)?([^】*」：:]{2,22})(?:】|\*\*|」)?[：:]?$/;
  const knownHeadingRe =
    /核心结论|总结|概览|各维度|对比|变化|异动|价格|促销|卖点|运营建议|跟进|应对|行动|建议|风险|数据说明|补充/;

  const rawSections: ReportSection[] = [];
  let current: ReportSection | null = null;

  for (const line of lines) {
    const isMdHeading = /^#{1,4}\s+/.test(line);
    const isBracketHeading = /^(?:【[^】]+】|「[^」]+」|\*\*[^*]{2,20}\*\*)[：:]?$/.test(line);
    const match = line.match(headingRe);

    if (
      match &&
      (isMdHeading ||
        isBracketHeading ||
        (line.length <= 24 && knownHeadingRe.test(match[1])))
    ) {
      const title = match[1].replace(/\*\*/g, "").trim();
      current = { title, items: [], paragraphs: [] };
      rawSections.push(current);
      continue;
    }

    if (!current) {
      current = { title: "核心结论", items: [], paragraphs: [] };
      rawSections.push(current);
    }

    const isBullet = /^(?:[-*•]|\d+[.)、])\s+/.test(line);
    if (isBullet) {
      current.items.push(
        line
          .replace(/^(?:[-*•]|\d+[.)、])\s+/, "")
          .replace(/\*\*/g, "")
          .trim(),
      );
    } else {
      current.paragraphs.push(line.replace(/\*\*/g, "").trim());
    }
  }

  // Separate executive summary banner from card sections
  let summaryTitle = "核心结论";
  let summaryLines: string[] = [];
  const cardSections: ReportSection[] = [];

  for (const sec of rawSections) {
    if (
      summaryLines.length === 0 &&
      /核心结论|总体结论|总结|摘要/.test(sec.title)
    ) {
      summaryTitle = sec.title;
      summaryLines = [...sec.paragraphs, ...sec.items];
    } else if (sec.items.length > 0 || sec.paragraphs.length > 0) {
      // Promote short paragraphs into scannable bullets if there are no explicit bullets
      if (sec.items.length === 0 && sec.paragraphs.length > 0) {
        const splitItems = sec.paragraphs
          .flatMap((p) => p.split(/(?<=[。；;])\s*/))
          .map((s) => s.trim())
          .filter(Boolean);
        cardSections.push({ title: sec.title, items: splitItems, paragraphs: [] });
      } else {
        cardSections.push(sec);
      }
    }
  }

  const hasStructured =
    cardSections.length >= 1 && (summaryLines.length > 0 || cardSections.length >= 2);

  return {
    summaryTitle,
    summaryLines,
    sections: cardSections,
    hasStructured,
    cleanedRaw,
  };
}

function toneForTitle(title: string) {
  if (/建议|动作|应对|优化|跟进|策略/.test(title)) {
    return {
      border: "border-emerald-200/80 dark:border-emerald-500/30",
      headBg: "bg-emerald-50/70 dark:bg-emerald-500/10",
      accent: "text-emerald-700 dark:text-emerald-300",
      dot: "bg-emerald-500",
      Icon: CheckCircle2,
    };
  }
  if (/风险|异常|预警|局限|未采集|注意/.test(title)) {
    return {
      border: "border-amber-200/80 dark:border-amber-500/30",
      headBg: "bg-amber-50/70 dark:bg-amber-500/10",
      accent: "text-amber-700 dark:text-amber-300",
      dot: "bg-amber-500",
      Icon: AlertTriangle,
    };
  }
  if (/维度|对比|变化|概览|价格|促销|卖点|主图|标题/.test(title)) {
    return {
      border: "border-indigo-200/80 dark:border-indigo-500/30",
      headBg: "bg-indigo-50/70 dark:bg-indigo-500/10",
      accent: "text-indigo-700 dark:text-indigo-300",
      dot: "bg-indigo-500",
      Icon: BarChart3,
    };
  }
  return {
    border: "border-border",
    headBg: "bg-surface-subtle/60",
    accent: "text-foreground",
    dot: "bg-foreground/60",
    Icon: Lightbulb,
  };
}

export function StructuredCompetitorReportView({
  content,
}: {
  content?: string | null;
}) {
  const parsed = React.useMemo(
    () => parseCompetitorReport(content ?? ""),
    [content],
  );

  if (!parsed.cleanedRaw) {
    return (
      <div className="rounded-xl border border-dashed border-border py-14 text-center text-xs text-muted-foreground">
        暂无分析报告，点击右上角按钮即可生成结构化变动报告。
      </div>
    );
  }

  if (!parsed.hasStructured) {
    return (
      <div className="rounded-xl border border-border bg-surface p-6">
        <MarkdownContent content={parsed.cleanedRaw} />
      </div>
    );
  }

  const gridCols =
    parsed.sections.length === 1
      ? "grid-cols-1"
      : parsed.sections.length === 2
        ? "grid-cols-1 lg:grid-cols-2"
        : "grid-cols-1 lg:grid-cols-3";

  return (
    <div className="space-y-5">
      {/* Top Executive Summary Banner */}
      {parsed.summaryLines.length > 0 && (
        <div className="rounded-xl border border-border bg-surface-subtle/50 px-5 py-4">
          <div className="flex flex-wrap items-start gap-3">
            <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1 text-xs font-semibold text-foreground">
              <Sparkles className="h-3.5 w-3.5 text-accent" />
              {parsed.summaryTitle}
            </span>
            <div className="min-w-0 flex-1 space-y-1.5 text-base leading-relaxed text-foreground">
              {parsed.summaryLines.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Categorized Multi-Column Cards */}
      {parsed.sections.length > 0 && (
        <div className={cn("grid gap-4", gridCols)}>
          {parsed.sections.map((sec, idx) => {
            const tone = toneForTitle(sec.title);
            const Icon = tone.Icon;
            const allPoints = [
              ...sec.paragraphs,
              ...sec.items,
            ];
            return (
              <article
                key={idx}
                className={cn(
                  "flex flex-col overflow-hidden rounded-xl border bg-surface",
                  tone.border,
                )}
              >
                <header
                  className={cn(
                    "flex items-center justify-between border-b border-border-subtle px-4 py-3",
                    tone.headBg,
                  )}
                >
                  <div
                    className={cn(
                      "flex items-center gap-2 text-base font-semibold",
                      tone.accent,
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span>{sec.title}</span>
                  </div>
                  <span className="rounded-full bg-surface/80 px-2.5 py-0.5 text-xs font-medium tabular-nums text-muted-foreground">
                    {allPoints.length} 条
                  </span>
                </header>
                <ul className="divide-y divide-border-subtle px-4 py-2 text-sm leading-relaxed text-foreground-secondary">
                  {allPoints.map((itemText, iIdx) => {
                    const tagMatch = itemText.match(
                      /^([\u4e00-\u9fa5A-Za-z0-9_/\-（）()]{2,20})[：:]\s*(.+)$/,
                    );
                    return (
                      <li key={iIdx} className="flex items-start gap-2.5 py-2.5">
                        <span
                          className={cn(
                            "mt-2 h-1.5 w-1.5 shrink-0 rounded-full",
                            tone.dot,
                          )}
                        />
                        <span className="min-w-0 flex-1">
                          {tagMatch ? (
                            <>
                              <strong className="mr-1.5 inline-block rounded bg-surface-subtle px-1.5 py-0.5 text-xs font-semibold text-foreground">
                                {tagMatch[1]}
                              </strong>
                              {tagMatch[2]}
                            </>
                          ) : (
                            itemText
                          )}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
