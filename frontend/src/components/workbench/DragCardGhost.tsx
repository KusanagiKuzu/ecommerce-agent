import * as React from "react";
import { GripVertical } from "lucide-react";

interface DragCardGhostProps {
  ghostRef: React.RefObject<HTMLDivElement | null>;
  icon: React.ReactNode;
  title: string;
  description: string;
  metaTag?: string;
  stageLabel: string;
  targetHint: string;
  hasActiveTarget: boolean;
  initialX: number;
  initialY: number;
}

export function DragCardGhost({
  ghostRef,
  icon,
  title,
  description,
  metaTag,
  stageLabel,
  targetHint,
  hasActiveTarget,
  initialX,
  initialY,
}: DragCardGhostProps) {
  return (
    <div
      ref={ghostRef}
      data-floating="true"
      aria-hidden="true"
      style={{
        position: "fixed",
        left: 0,
        top: 0,
        zIndex: 70,
        pointerEvents: "none",
        transform: `translate3d(${initialX - 28}px, ${initialY - 26}px, 0)`,
        willChange: "transform",
      }}
      className="w-[292px] max-w-[calc(100vw-2rem)] select-none"
    >
      <div
        className={`wb-ghost-pop overflow-hidden rounded-xl border bg-[#FFFFFF] shadow-[0_14px_34px_rgba(22,22,20,0.16),0_2px_6px_rgba(22,22,20,0.08)] transition-colors ${
          hasActiveTarget ? "border-[#0F5C43]" : "border-[#161614]"
        }`}
      >
        <div
          className={`h-[2px] w-full transition-colors ${
            hasActiveTarget ? "bg-[#0F5C43]" : "bg-[#161614]"
          }`}
        />
        <div className="px-3.5 py-3">
          <div className="flex items-center gap-2">
            <GripVertical className="size-3.5 shrink-0 text-[#8A8882]" strokeWidth={1.8} />
            <span className="shrink-0">{icon}</span>
            <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-[#161614]">
              {title}
            </span>
            <span className="shrink-0 rounded bg-[#F4F3EE] px-1.5 py-0.5 text-[11px] font-medium text-[#5C5B56] tabular-nums">
              阶段 {stageLabel}
            </span>
          </div>
          <p className="mt-1.5 line-clamp-1 text-xs leading-relaxed text-[#5C5B56]">
            {description}
          </p>
          <div className="mt-2 flex items-center justify-between gap-2 border-t border-[#F1EFEA] pt-2 text-[11px]">
            <span className="truncate text-[#8A8882]">
              {metaTag || "按住拖动调整位置"}
            </span>
            <span
              className={`shrink-0 rounded px-1.5 py-0.5 font-medium transition-colors ${
                hasActiveTarget
                  ? "bg-[#EBF4F0] text-[#0F5C43]"
                  : "bg-[#F4F3EE] text-[#5C5B56]"
              }`}
            >
              {targetHint}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
