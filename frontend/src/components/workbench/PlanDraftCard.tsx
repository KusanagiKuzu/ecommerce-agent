import { Check, Layers } from "lucide-react";

import type { Playbook } from "../../api/workbench";

export interface PlanDraftState {
  messageId: string;
  playbook: Playbook;
  needsApproval: boolean;
  status: "pending" | "applied" | "dismissed";
}

interface PlanDraftCardProps {
  draft: PlanDraftState;
  disabled: boolean;
  onApply: () => void;
  onDismiss: () => void;
}

export function PlanDraftCard({ draft, disabled, onApply, onDismiss }: PlanDraftCardProps) {
  const { playbook, status } = draft;
  const stages = new Map<number, string[]>();
  for (const blk of playbook.blocks) {
    const stage = blk.stage || 1;
    stages.set(stage, [...(stages.get(stage) ?? []), blk.title]);
  }
  const orderedStages = [...stages.entries()].sort((a, b) => a[0] - b[0]);
  const targetLabel = playbook.target.keyword || playbook.target.sku || playbook.target.store || "待确认对象";

  return (
    <div className="mt-2.5 rounded-xl border border-[#DDDAD2] border-l-2 border-l-[#0F5C43] bg-[#FFFFFF] p-3.5 text-xs leading-relaxed text-[#161614] shadow-[0_2px_10px_rgba(22,22,20,0.05)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#F1EFEA] pb-2.5">
        <div className="flex min-w-0 items-center gap-1.5 font-semibold text-[#161614]">
          <Layers aria-hidden="true" className="size-3.5 shrink-0 text-[#0F5C43]" strokeWidth={1.75} />
          <span className="truncate">{playbook.name || "方案草案"}</span>
        </div>
        <span className="shrink-0 rounded bg-[#F4F3EE] px-2 py-0.5 text-[11px] text-[#5C5B56]">
          {targetLabel} · {playbook.blocks.length} 个模块
        </span>
      </div>

      <ol className="mt-2.5 space-y-1.5 text-[#3E3D39]">
        {orderedStages.map(([stage, titles]) => (
          <li key={stage} className="flex items-start gap-2">
            <span className="mt-0.5 shrink-0 font-mono text-[11px] text-[#8A8882]">
              {String(stage).padStart(2, "0")}
            </span>
            <span className="min-w-0 break-words">{titles.join("、")}</span>
          </li>
        ))}
      </ol>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#F1EFEA] pt-2.5">
        {status === "pending" ? (
          <>
            <button
              type="button"
              disabled={disabled}
              data-tour="apply-draft-btn"
              onClick={onApply}
              className="rounded-lg bg-[#0F5C43] px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-[#0B4A35] active:scale-[0.98] disabled:opacity-50"
            >
              应用到右侧工作台
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={onDismiss}
              className="px-2 py-1 text-xs text-[#8A8882] transition-colors hover:text-[#161614] disabled:opacity-50"
            >
              暂不应用
            </button>
          </>
        ) : status === "applied" ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-[#0F5C43]">
            <Check aria-hidden="true" className="size-3.5" strokeWidth={2} />
            已应用到右侧工作台
          </span>
        ) : (
          <span className="text-xs text-[#8A8882]">已忽略，右侧方案未改动</span>
        )}
      </div>
    </div>
  );
}
