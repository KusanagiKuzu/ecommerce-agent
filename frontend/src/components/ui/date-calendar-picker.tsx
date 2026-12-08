import * as React from "react";
import { Calendar, ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

interface DateCalendarPickerProps {
  value: string;
  onChange: (nextDate: string) => void;
  availableDates?: string[];
  className?: string;
}

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];
const EMPTY_DATES: string[] = [];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatYmd(year: number, monthIndex: number, day: number): string {
  return `${year}-${pad2(monthIndex + 1)}-${pad2(day)}`;
}

function parseYmd(ymd: string): { year: number; monthIndex: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ymd);
  if (!m) return null;
  const year = Number(m[1]);
  const monthIndex = Number(m[2]) - 1;
  if (monthIndex < 0 || monthIndex > 11) return null;
  return { year, monthIndex };
}

export function DateCalendarPicker({
  value,
  onChange,
  availableDates = EMPTY_DATES,
  className,
}: DateCalendarPickerProps) {
  const [open, setOpen] = React.useState(false);
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const wasOpenRef = React.useRef(false);

  const today = React.useMemo(() => {
    const now = new Date();
    return formatYmd(now.getFullYear(), now.getMonth(), now.getDate());
  }, []);

  const firstAvailableDate = availableDates[0] ?? "";

  const initialView = React.useMemo(() => {
    const fromVal = parseYmd(value);
    if (fromVal) return fromVal;
    const fromAvail = firstAvailableDate ? parseYmd(firstAvailableDate) : null;
    if (fromAvail) return fromAvail;
    const now = new Date();
    return { year: now.getFullYear(), monthIndex: now.getMonth() };
  }, [value, firstAvailableDate]);

  const [viewYear, setViewYear] = React.useState(initialView.year);
  const [viewMonth, setViewMonth] = React.useState(initialView.monthIndex);

  React.useEffect(() => {
    // 仅在弹窗由关闭变为打开时同步展示月份，避免父组件重渲染覆盖用户手动切换的上/下月视图
    if (open && !wasOpenRef.current) {
      const target = parseYmd(value) || initialView;
      setViewYear(target.year);
      setViewMonth(target.monthIndex);
    }
    wasOpenRef.current = open;
  }, [open, value, initialView]);

  React.useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const availableSet = React.useMemo(() => new Set(availableDates), [availableDates]);

  const cells = React.useMemo(() => {
    const firstDay = new Date(viewYear, viewMonth, 1);
    const startWeekday = (firstDay.getDay() + 6) % 7; // Monday = 0
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const list: Array<{ ymd: string; day: number } | null> = [];
    for (let i = 0; i < startWeekday; i++) list.push(null);
    for (let d = 1; d <= daysInMonth; d++) {
      list.push({ ymd: formatYmd(viewYear, viewMonth, d), day: d });
    }
    return list;
  }, [viewYear, viewMonth]);

  const shiftMonth = (delta: number) => {
    const d = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(d.getFullYear());
    setViewMonth(d.getMonth());
  };

  const handleSelect = (ymd: string) => {
    onChange(ymd);
    setOpen(false);
  };

  return (
    <div ref={containerRef} className={cn("relative inline-block", className)}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label="选择经营日期"
        aria-expanded={open}
        className="inline-flex h-9 min-w-[166px] items-center justify-between gap-2 rounded-lg border border-border-subtle bg-surface-subtle/60 px-3 text-xs font-medium tabular-nums text-foreground shadow-2xs transition-colors hover:bg-surface-hover focus:outline-none focus:ring-2 focus:ring-primary/30 cursor-pointer"
      >
        <span className="inline-flex items-center gap-1.5">
          <Calendar className="h-4 w-4 text-muted-foreground shrink-0" />
          <span>{value || "选择经营日期"}</span>
        </span>
        <ChevronDown className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="经营日期日历"
          className="absolute right-0 top-full z-50 mt-2 w-[312px] rounded-xl border border-border bg-surface p-3.5 shadow-xl"
        >
          {/* Month navigation header */}
          <div className="mb-3 flex items-center justify-between">
            <button
              type="button"
              onClick={() => shiftMonth(-1)}
              aria-label="上个月"
              className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground cursor-pointer"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <div className="text-sm font-semibold tabular-nums text-foreground">
              {viewYear}年 {viewMonth + 1}月
            </div>
            <button
              type="button"
              onClick={() => shiftMonth(1)}
              aria-label="下个月"
              className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground cursor-pointer"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>

          {/* Weekday header */}
          <div className="mb-1.5 grid grid-cols-7 text-center text-xs font-medium text-muted-foreground">
            {WEEKDAYS.map((w) => (
              <div key={w} className="py-1">
                {w}
              </div>
            ))}
          </div>

          {/* Day grid */}
          <div className="grid grid-cols-7 gap-1">
            {cells.map((cell, idx) => {
              if (!cell) {
                return <div key={`empty-${idx}`} className="h-9" />;
              }
              const isSelected = cell.ymd === value;
              const hasData = availableSet.has(cell.ymd);
              const isToday = cell.ymd === today;
              const isFuture = cell.ymd > today;
              return (
                <button
                  key={cell.ymd}
                  type="button"
                  disabled={isFuture}
                  onClick={() => handleSelect(cell.ymd)}
                  title={
                    hasData
                      ? `${cell.ymd}（已有经营数据）`
                      : isFuture
                        ? "不可选未来日期"
                        : cell.ymd
                  }
                  className={cn(
                    "relative flex h-9 flex-col items-center justify-center rounded-lg text-xs tabular-nums transition-colors",
                    isFuture
                      ? "cursor-not-allowed text-muted-foreground/35"
                      : "cursor-pointer",
                    isSelected
                      ? "bg-primary font-semibold text-primary-foreground shadow-2xs"
                      : hasData
                        ? "font-semibold text-foreground hover:bg-surface-hover"
                        : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
                    isToday && !isSelected && "ring-1 ring-border-strong",
                  )}
                >
                  <span>{cell.day}</span>
                  {hasData && (
                    <span
                      className={cn(
                        "mt-0.5 h-1 w-1 rounded-full",
                        isSelected ? "bg-primary-foreground" : "bg-accent",
                      )}
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* Footer legend + shortcuts */}
          <div className="mt-3 flex items-center justify-between border-t border-border-subtle pt-2.5 text-xs">
            <span className="inline-flex items-center gap-1.5 text-muted-foreground">
              <span className="h-1.5 w-1.5 rounded-full bg-accent" />
              圆点表示有数据
            </span>
            <div className="flex items-center gap-2">
              {availableDates[0] && (
                <button
                  type="button"
                  onClick={() => handleSelect(availableDates[0])}
                  className="font-medium text-accent hover:underline cursor-pointer"
                >
                  最新有数日
                </button>
              )}
              <button
                type="button"
                onClick={() => handleSelect(today)}
                className="font-medium text-foreground-secondary hover:text-foreground cursor-pointer"
              >
                今天
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
