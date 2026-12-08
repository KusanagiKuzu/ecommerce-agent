import * as React from "react";
import { AlertTriangle, CheckCircle2, ClipboardCheck, Lightbulb } from "lucide-react";
import { MarkdownContent } from "@/components/chat/MarkdownContent";
import { cn } from "@/lib/utils";

interface DiagnosisSubSection {
  name: string;
  items: string[];
}

interface DiagnosisBlock {
  title: string;
  summary: string;
  sections: DiagnosisSubSection[];
}

function parseStructuredDiagnosis(text: string): {
  blocks: DiagnosisBlock[];
  hasStructured: boolean;
  cleanedRaw: string;
} {
  const cleanedRaw = String(text || "")
    .replace(/\r\n/g, "\n")
    .replace(/\s*\[\s*(?:\d+|日报[^\]]*)\s*\]/g, "")
    .trim();

  if (!cleanedRaw) {
    return { blocks: [], hasStructured: false, cleanedRaw: "" };
  }

  const lines = cleanedRaw
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

  const blocks: DiagnosisBlock[] = [];
  let currentBlock: DiagnosisBlock | null = null;
  let currentSub: DiagnosisSubSection | null = null;
  let docHeading = "";

  const subHeadingRe =
    /^(?:#{1,4}\s*)?(?:\*\*)?(原因线索|根因分析|排查项|核查项|建议动作|优化建议|处理建议)(?:\*\*)?[：:]?$/;
  const sectionTitleRe = /^【([^】]+)】(.*)$/;

  for (const line of lines) {
    const secMatch = line.match(sectionTitleRe);
    if (secMatch) {
      const label = secMatch[1].trim();
      const rest = secMatch[2].trim();
      if (!currentBlock && !rest && /经营诊断|诊断报告/.test(label)) {
        docHeading = label;
        continue;
      }
      currentBlock = { title: label, summary: rest, sections: [] };
      blocks.push(currentBlock);
      currentSub = null;
      continue;
    }

    const subMatch = line.match(subHeadingRe);
    if (subMatch) {
      if (!currentBlock) {
        currentBlock = { title: docHeading || "诊断结论", summary: "", sections: [] };
        blocks.push(currentBlock);
      }
      currentSub = { name: subMatch[1], items: [] };
      currentBlock.sections.push(currentSub);
      continue;
    }

    const bullet = line.replace(/^(?:[-*•]|\d+[.)、])\s*/, "").trim();
    if (currentSub) {
      currentSub.items.push(bullet);
    } else if (currentBlock) {
      currentBlock.summary = currentBlock.summary
        ? `${currentBlock.summary}\n${line}`
        : line;
    } else {
      currentBlock = { title: docHeading || "经营诊断", summary: line, sections: [] };
      blocks.push(currentBlock);
    }
  }

  const hasStructured = blocks.some((b) => b.sections.some((s) => s.items.length > 0));
  return { blocks, hasStructured, cleanedRaw };
}

function toneForSection(name: string) {
  if (/原因|根因/.test(name)) {
    return {
      border: "border-amber-200/80 dark:border-amber-500/30",
      headBg: "bg-amber-50/70 dark:bg-amber-500/10",
      accent: "text-amber-700 dark:text-amber-300",
      dot: "bg-amber-500",
      Icon: AlertTriangle,
    };
  }
  if (/排查|核查/.test(name)) {
    return {
      border: "border-indigo-200/80 dark:border-indigo-500/30",
      headBg: "bg-indigo-50/70 dark:bg-indigo-500/10",
      accent: "text-indigo-700 dark:text-indigo-300",
      dot: "bg-indigo-500",
      Icon: ClipboardCheck,
    };
  }
  if (/建议|动作|优化|处理/.test(name)) {
    return {
      border: "border-emerald-200/80 dark:border-emerald-500/30",
      headBg: "bg-emerald-50/70 dark:bg-emerald-500/10",
      accent: "text-emerald-700 dark:text-emerald-300",
      dot: "bg-emerald-500",
      Icon: CheckCircle2,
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

export function StructuredDiagnosisView({ content }: { content?: string | null }) {
  const parsed = React.useMemo(() => parseStructuredDiagnosis(content ?? ""), [content]);

  if (!parsed.cleanedRaw) {
    return (
      <div className="rounded-xl border border-dashed border-border py-14 text-center text-xs text-muted-foreground">
        暂无 AI 异常诊断报告，点击右上角「AI 排查异常」即可生成分类诊断。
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

  return (
    <div className="space-y-6">
      {parsed.blocks.map((block, bIdx) => (
        <section key={bIdx} className="space-y-4">
          {/* Executive Summary Banner */}
          <div className="rounded-xl border border-border bg-surface-subtle/45 px-5 py-4">
            <div className="flex flex-wrap items-start gap-3">
              <span className="inline-flex shrink-0 items-center rounded-full bg-danger-soft px-2.5 py-0.5 text-xs font-semibold text-danger border border-danger-border">
                {block.title}
              </span>
              {block.summary && (
                <p className="min-w-0 flex-1 whitespace-pre-line text-base leading-relaxed text-foreground">
                  {block.summary}
                </p>
              )}
            </div>
          </div>

          {/* 3-Column Categorized Cards: 原因线索 | 排查项 | 建议动作 */}
          {block.sections.some((s) => s.items.length > 0) && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              {block.sections
                .filter((sub) => sub.items.length > 0)
                .map((sub, sIdx) => {
                  const tone = toneForSection(sub.name);
                  const Icon = tone.Icon;
                  return (
                    <article
                      key={sIdx}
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
                        <div className={cn("flex items-center gap-2 text-base font-semibold", tone.accent)}>
                          <Icon className="h-4 w-4 shrink-0" />
                          <span>{sub.name}</span>
                        </div>
                        <span className="rounded-full bg-surface/80 px-2.5 py-0.5 text-xs font-medium tabular-nums text-muted-foreground">
                          {sub.items.length} 项
                        </span>
                      </header>
                      <ul className="divide-y divide-border-subtle px-4 py-2 text-base leading-relaxed text-foreground-secondary">
                        {sub.items.map((itemText, iIdx) => {
                          const skuMatch = itemText.match(
                            /^([\u4e00-\u9fa5A-Za-z0-9_-]{2,24})[：:]\s*(.+)$/,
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
                                {skuMatch ? (
                                  <>
                                    <strong className="mr-1.5 inline-block rounded bg-surface-subtle px-1.5 py-0.5 text-xs font-semibold text-foreground">
                                      {skuMatch[1]}
                                    </strong>
                                    {skuMatch[2]}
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
        </section>
      ))}
    </div>
  );
}
