import { useEffect, useMemo, useState } from "react";
import { Activity, ChevronDown, Cpu, LoaderCircle, Wrench } from "lucide-react";
import type { TraceEvent } from "@/api/aiWorkspace";
import { cn } from "@/lib/utils";

function stepsFor(events: TraceEvent[]) {
  const steps: TraceEvent[] = [];
  for (const event of events) {
    const index = event.type === "model_end"
      ? steps.findIndex(s => s.type === "model_start" && s.call_id === event.call_id)
      : event.type === "tool_end"
        ? steps.findIndex(s => s.type === "tool_start" && s.tool === event.tool)
        : -1;
    if (index < 0) steps.push(event);
    else steps[index] = { ...steps[index], ...event };
  }
  return steps;
}

function Waiting() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return <>
    <LoaderCircle className="size-3.5 animate-spin" />
    进行中{seconds > 0 && ` · ${seconds}s`}
  </>;
}

function stepState(event: TraceEvent, live: boolean) {
  if (event.type.endsWith("_start")) return live ? <Waiting /> : "未收到结束记录";
  if (event.status === "cancelled") return "已停止";
  if (event.status === "error") return "调用失败";
  return event.type === "tool_end" ? "已返回" : "已响应";
}

export function ExecutionTrace({ events, live, latest }: {
  events: TraceEvent[]; live: boolean; latest: boolean;
}) {
  const [expanded, setExpanded] = useState<boolean>();
  const steps = useMemo(() => stepsFor(events), [events]);
  const models = steps.filter(s => s.type.startsWith("model_"));
  const totals = models.map(m => m.total_tokens);
  const completeUsage = totals.length > 0 && totals.every(t => t != null);
  const show = expanded ?? latest;
  return (
    <section className="mb-4 rounded-xl border border-border-subtle bg-surface text-xs text-foreground-secondary tabular-nums">
      <button type="button" aria-expanded={show} onClick={() => setExpanded(!show)}
        className="flex w-full cursor-pointer items-center gap-2 rounded-xl px-3 py-2.5 text-left hover:bg-surface-hover">
        <Activity aria-hidden className="size-4 shrink-0" />
        <span className="flex flex-1 flex-wrap items-center gap-x-3 gap-y-1">
          <strong className="font-medium text-foreground">执行过程</strong>
          <span>模型 {models.length} 次 · 工具 {steps.length - models.length} 次</span>
          {completeUsage && <span>{totals.reduce((sum, t) => sum + t, 0).toLocaleString()} Tokens</span>}
          {steps.some(s => s.status === "error") && <span className="text-danger">有调用失败</span>}
        </span>
        <ChevronDown className={cn("size-4 shrink-0", show && "rotate-180")} />
      </button>
      {show && <ol className="border-t border-border-subtle px-3 py-1" aria-live="polite">
        {steps.map((s, i) => {
          const model = s.type.startsWith("model_");
          const Icon = model ? Cpu : Wrench;
          return <li key={s.call_id ?? i} className="flex flex-wrap items-start gap-x-2 gap-y-1 py-2 leading-5">
            <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
            <div className="min-w-0 flex-1 basis-32 [overflow-wrap:anywhere]">
              <div className="font-medium text-foreground">
                {model ? s.stage || "调用模型" : `调用工具 · ${s.tool || "未命名"}`}
              </div>
              {model && <div className="flex flex-wrap gap-x-2 text-muted-foreground">
                <span>{s.model}</span>
                {s.prompt_tokens != null && <span>输入 {s.prompt_tokens}</span>}
                {s.completion_tokens != null && <span>输出 {s.completion_tokens}</span>}
                {s.total_tokens != null && <span>{s.total_tokens} Tokens</span>}
                {s.type === "model_end" && s.total_tokens == null && <span>未返回总用量</span>}
              </div>}
            </div>
            <span className={cn("ml-auto inline-flex items-center gap-1.5", s.status === "error" && "text-danger")}>
              {stepState(s, live)}
              {s.elapsed_ms != null && <span>{s.elapsed_ms < 1000 ? `${s.elapsed_ms} ms` : `${(s.elapsed_ms / 1000).toFixed(2)} s`}</span>}
            </span>
          </li>;
        })}
      </ol>}
    </section>
  );
}
