import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Blocks, Pin, Plus, X } from "lucide-react";
import { skillKey, skillsApi, type Skill } from "@/api/skills";
import { cn } from "@/lib/utils";

export function useSkills(input: string, setInput: (s: string) => void, session: string | null) {
  const { data = [], isLoading, error } = useQuery({ queryKey: skillKey(), queryFn: skillsApi.list });
  const [picked, setPicked] = React.useState<Skill>();
  const [pin, setPin] = React.useState(false);
  const [automatic, setAutomatic] = React.useState(true);
  const [dismissed, setDismissed] = React.useState(false);
  const [index, setIndex] = React.useState(0);
  const [center, setCenter] = React.useState<{ brief?: string; create?: boolean }>();
  const [recent, setRecent] = React.useState<string[]>([]);
  const textarea = React.useRef<HTMLTextAreaElement>(null);
  const pinnedBySession = React.useRef(new Map<string, Skill>());
  const selected = picked && (data.find((item) => item.id === picked.id) ?? picked);
  const slash = /^\/([^/\s]*)$/u.exec(input);
  const open = !!slash && !dismissed;
  const query = slash?.[1].toLowerCase() ?? "";
  const matches = data.filter(s => s.enabled &&
    [s.display_name, s.name, s.role, s.description, ...s.triggers].join(" ").toLowerCase().includes(query))
    .sort((a,b) => recent.indexOf(b.id) - recent.indexOf(a.id));
  const active = Math.min(index, matches.length);
  const reset = () => {
    if (session) pinnedBySession.current.delete(session);
    setPicked(undefined); setPin(false); setDismissed(true);
  };
  const switchSession = (id: string | null) => {
    const saved = id ? pinnedBySession.current.get(id) : undefined;
    setPicked(saved);
    setPin(!!saved);
    setDismissed(true);
    setCenter(undefined);
  };
  React.useEffect(() => {
    if (session && pin && picked) pinnedBySession.current.set(session, picked);
    else if (session) pinnedBySession.current.delete(session);
  }, [session, pin, picked]);
  React.useEffect(() => {
    if (isLoading || error) return;
    const enabled = new Set(data.filter(s => s.enabled).map(s => s.id));
    for (const [id, skill] of pinnedBySession.current) {
      if (!enabled.has(skill.id)) pinnedBySession.current.delete(id);
    }
    if (picked && !enabled.has(picked.id)) {
      setPicked(undefined); setPin(false);
    }
  }, [data, picked, error, isLoading]);
  React.useEffect(() => {
    if (open) document.getElementById("skill-option-" + active)?.scrollIntoView({block: "nearest"});
  }, [active, open]);

  const choose = (item?: Skill) => {
    if (slash) setInput("");
    setDismissed(true);
    if (!item) {
      setCenter({ create: true });
      return;
    }
    setPicked(item);
    setRecent(prev => [...prev.filter(id => id !== item.id), item.id].slice(-10));
    setCenter(undefined);
    requestAnimationFrame(() => textarea.current?.focus());
  };

  function onKey(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return true;
    if (!open) return false;
    if (e.key === "Escape") setDismissed(true);
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const n = matches.length + 1;
      setIndex((active + (e.key === "ArrowUp" ? -1 : 1) + n) % n);
    } else if (e.key === "Enter" && !e.shiftKey) {
      if (!isLoading) choose(matches[active]);
    } else return false;
    e.preventDefault();
    return true;
  }

  const panel = <>
    {open && <div role="listbox" aria-label="选择技能" id="skill-menu"
      className="absolute inset-x-0 bottom-full z-30 mb-2 max-h-[min(42vh,340px)] overflow-y-auto rounded-xl border border-border bg-surface p-1.5 shadow-lg">
      <div className="flex items-center justify-between px-3 py-2 text-xs text-muted-foreground">
        {isLoading ? "加载技能…" : error ? "技能加载失败" : matches.length ? "选择本轮角色" : "没有匹配的技能"}
        <span>↑ ↓ 选择 · Enter 确认 · Esc 关闭</span>
      </div>
      {[...matches, undefined].map((item, i) => <button key={item?.id ?? "new"}
        id={"skill-option-" + i} type="button" role="option" aria-selected={i === active}
        onMouseDown={e => e.preventDefault()} onClick={() => choose(item)}
        className={cn("flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-surface-hover", i === active && "bg-surface-subtle")}>
        {item ? <Blocks size={15}/> : <Plus size={15}/>}
        <span className="shrink-0">{item?.display_name ?? "创建技能"}</span>
        <span className="truncate text-xs text-muted-foreground">{item?.role} {item?.description}</span>
      </button>)}
    </div>}
    {selected && <div className="mx-3 mt-3 inline-flex max-w-[90%] items-center gap-2 rounded-lg bg-surface-subtle px-2.5 py-1 text-xs">
      <Blocks size={13}/><span className="truncate">{selected.display_name} · {selected.role}</span>
      <button type="button" className="inline-flex shrink-0 items-center gap-1" aria-pressed={pin}
        onClick={() => setPin(!pin)} title="在当前会话持续使用"><Pin size={12}/>{pin ? "本会话" : "仅本轮"}</button>
      <button type="button" onClick={reset} aria-label="移除技能"><X size={14}/></button>
    </div>}
  </>;

  const controls = <div className="flex items-center gap-1 text-xs text-muted-foreground">
    <button type="button" className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-surface-hover"
      title="打开技能中心，输入 / 快速选择" onClick={() => {setDismissed(true); setCenter({});}}>
      <Blocks size={14}/> 技能 <kbd className="hidden rounded border border-border px-1 text-[10px] sm:inline">/</kbd>
    </button>
    {!selected && <button type="button" aria-pressed={automatic} onClick={() => setAutomatic(!automatic)}
      title="切换自动选择技能或普通对话" className="rounded px-1 py-1 hover:bg-surface-hover">{automatic ? "自动匹配" : "普通对话"}</button>}
  </div>;

  return { data, center, setCenter, choose, panel, controls, selected, reset, switchSession, textarea, onKey, open,
    onInput: (value: string) => { setDismissed(false); setIndex(0); setInput(value); },
    sent: () => { if (!pin) setPicked(current => current?.id === picked?.id ? undefined : current); },
    mode: automatic ? "auto" as const : "off" as const,
    consume: () => { if (open) choose(matches[active]); return open; },
  };
}
