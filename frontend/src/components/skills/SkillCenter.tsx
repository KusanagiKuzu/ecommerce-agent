import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, Plus, Sparkles, Upload } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { skillKey, skillsApi, type Skill } from "@/api/skills";
import { empty, field, SkillEditor, type EditorState } from "./SkillEditor";

interface Props {
  items: Skill[];
  initial: {create?: boolean; brief?: string};
  onChoose: (item: Skill) => void;
  onClose: () => void;
  onUnavailable: (id: string) => void;
}

export function SkillCenter({items, initial, onChoose, onClose, onUnavailable}: Props) {
  const qc = useQueryClient();
  const [creating, setCreating] = React.useState(!!initial.create);
  const [editor, setEditor] = React.useState<EditorState>();
  const [brief, setBrief] = React.useState(initial.brief ?? "");
  const [evidence, setEvidence] = React.useState("");
  const [output, setOutput] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [filter, setFilter] = React.useState("全部");
  const [error, setError] = React.useState("");
  const [test, setTest] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const file = React.useRef<HTMLInputElement>(null);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setError("");
    setBusy(true);
    try { await action(); }
    catch (e) { setError(e instanceof Error ? e.message : "操作失败，请重试"); }
    finally { setBusy(false); }
  }
  function back() {
    setEditor(undefined);
    setCreating(false);
    setError("");
    setTest("");
  }
  function close() {
    if (!busy && (!editor || window.confirm("放弃当前未保存的草稿？"))) onClose();
  }
  async function refresh() {
    setTest("");
    await qc.invalidateQueries({queryKey: skillKey()});
  }
  function change(item: Skill, prefs: Partial<Pick<Skill, "enabled" | "auto_select">>) {
    return run(async () => {
      await skillsApi.preferences(item, prefs);
      if (prefs.enabled === false) onUnavailable(item.id);
      await refresh();
    });
  }
  function edit(item: Skill, copy: boolean) {
    return run(async () => {
      const current = await skillsApi.detail(item.id);
      const { id, origin, revision, enabled, ...draft } = current;
      if (copy) {
        draft.name = draft.name.slice(0, 57).replace(/-+$/, "") + "-copy";
        draft.display_name += " 副本";
        draft.auto_select = false;
      }
      setEditor({draft, existing: copy ? undefined : current});
    });
  }
  function load(selected?: File) {
    if (!selected) return;
    void run(async () => {
      if (!/\.md$/i.test(selected.name) || selected.size > 65536) throw new Error("请选择 64 KiB 以内的 .md 文件");
      const raw = new TextDecoder("utf-8", {fatal:true}).decode(await selected.arrayBuffer());
      const result = await skillsApi.preview(raw);
      setEditor({draft:{...empty, ...result.draft}, imported:true,
        warnings:["导入前请检查正文和工具范围，确认来源可信。", ...result.warnings]});
    });
  }
  const visible = items.filter(s =>
    (filter === "全部" || (filter === "已停用" ? !s.enabled : filter === "内置" ? s.origin === "builtin" : s.origin !== "builtin")) &&
    [s.name, s.display_name, s.category, s.description, s.role].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  const title = editor ? (editor.existing ? "编辑技能" : "技能草稿") : creating ? "创建技能" : "技能中心";

  return <Dialog open onOpenChange={open => {if (!open) close();}}>
    <DialogContent className="flex max-h-[88dvh] w-[94vw] max-w-3xl flex-col gap-4 overflow-hidden p-5 sm:p-6">
      <div>
        <DialogTitle className="flex items-center gap-2">
          {creating && !editor && <button aria-label="返回技能中心" disabled={busy} onClick={back}><ArrowLeft size={16}/></button>}
          {title}
        </DialogTitle>
        <DialogDescription className="mt-1.5">
          {editor ? "确认身份、工作方法与工具范围。保存后仅当前账号可用。" :
            creating ? "描述一个常用的运营任务，或从空白模板开始。" : "选择专业角色，或把自己的工作方法保存为技能。"}
        </DialogDescription>
      </div>
      {error && <div role="alert" className="max-h-24 overflow-auto rounded-lg bg-danger-soft p-2 text-xs text-danger">{error}</div>}
      <input ref={file} hidden type="file" accept=".md" onChange={e => {load(e.target.files?.[0]); e.target.value = "";}}/>
      <div className="min-h-0 overflow-y-auto pr-1">
        {editor ? <SkillEditor state={editor} busy={busy} onCancel={back} onSave={draft => run(async () => {
          await skillsApi.save(draft, editor.existing, editor.imported);
          await refresh();
          setQuery(""); setFilter("我的"); back();
        })}/> : creating ? <div className="space-y-4">
          <label className="block text-sm">希望助手扮演谁，如何完成任务？
            <textarea autoFocus maxLength={12000} className={field + " mt-2"} rows={5} value={brief}
              placeholder="例如，扮演女装售后主管。从我提供的评价中找出版型问题，按商品整理原文证据和改善建议。"
              onChange={e => setBrief(e.target.value)}/>
          </label>
          <label className="block text-xs">分析依据（可选）
            <input maxLength={400} className={field + " mt-2"} value={evidence} onChange={e => setEvidence(e.target.value)}
              placeholder="可用哪些数据？缺少什么信息时需要先向你确认？"/>
          </label>
          <label className="block text-xs">交付要求（可选）
            <input maxLength={400} className={field + " mt-2"} value={output} onChange={e => setOutput(e.target.value)}
              placeholder="例如，先给结论，再按优先级列出核查清单"/>
          </label>
          <p className="text-xs leading-5 text-muted-foreground">生成前可编辑以上内容并移除敏感信息。生成草稿会调用已配置的模型，不执行工具或自动保存。</p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={!brief.trim() || busy} onClick={() => run(async () => {
              const draft = await skillsApi.generate([brief, evidence && "分析依据：" + evidence,
                output && "交付要求：" + output].filter(Boolean).join("\n"));
              setEditor({draft});
            })}><Sparkles size={14}/>{busy ? "处理中…" : "生成技能草稿"}</Button>
            <Button variant="outline" disabled={busy} onClick={() => setEditor({draft: {...empty, instructions:brief}})}>手动编写</Button>
            <Button variant="ghost" disabled={busy} onClick={() => file.current?.click()}>导入 Markdown</Button>
          </div>
        </div> : <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <input className={field + " min-w-36 flex-1"} placeholder="搜索名称、角色或分类" aria-label="搜索技能"
              value={query} onChange={e => {setQuery(e.target.value); setTest("");}}/>
            <Button variant="outline" disabled={busy} onClick={() => file.current?.click()}><Upload size={14}/> 导入</Button>
            <Button disabled={busy} onClick={() => {setCreating(true); setError("");}}><Plus size={14}/> 创建技能</Button>
          </div>
          <div className="flex flex-wrap gap-1">
            {["全部", "内置", "我的", "已停用"].map(f =>
              <Button key={f} size="sm" variant={filter === f ? "secondary" : "ghost"} onClick={() => setFilter(f)}>{f}</Button>)}
            <Button size="sm" variant="ghost" className="ml-auto" disabled={busy || !query.trim()}
              onClick={() => run(async () => {
                const {skill} = await skillsApi.match(query);
                setTest(skill ? "自动匹配 · " + skill.display_name : "未明确匹配，将使用普通对话");
              })}>测试匹配</Button>
          </div>
          {test && <div role="status" className="rounded-lg bg-surface-subtle p-3 text-xs">{test}</div>}
          {!visible.length && <p className="py-8 text-center text-sm text-muted-foreground">没有符合条件的技能</p>}
          <div className="grid gap-3 sm:grid-cols-2">
            {visible.map(item => <article key={item.id} className="flex min-w-0 flex-col gap-2 rounded-xl border border-border p-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="truncate text-sm font-semibold" title={item.display_name}>{item.display_name}</h3>
                <span className="shrink-0 text-[11px] text-muted-foreground">{item.origin === "builtin" ? "内置" : item.origin === "imported" ? "导入" : "个人"}</span>
              </div>
              <p className="truncate text-xs text-foreground-secondary">{item.role} · {item.category}</p>
              <p className="line-clamp-2 flex-1 text-xs leading-5 text-muted-foreground" title={item.description}>{item.description}</p>
              <div className="my-1 flex gap-4 text-xs">
                <label className="flex items-center gap-1"><input disabled={busy} type="checkbox" checked={item.enabled}
                  onChange={e => change(item, {enabled:e.target.checked})}/> 启用</label>
                <label className="flex items-center gap-1"><input disabled={busy || !item.enabled} type="checkbox" checked={item.auto_select}
                  onChange={e => change(item, {auto_select:e.target.checked})}/> 自动匹配</label>
              </div>
              <div className="flex flex-wrap items-center gap-1 border-t border-border-subtle pt-2">
                <Button size="sm" variant="secondary" disabled={!item.enabled || busy} onClick={() => onChoose(item)}>使用</Button>
                {item.origin !== "builtin" && <Button size="sm" variant="ghost" disabled={busy} onClick={() => edit(item,false)}>编辑</Button>}
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => edit(item,true)}>{item.origin === "builtin" ? "查看并复制" : "复制"}</Button>
                <Button size="sm" variant="ghost" aria-label={"导出 " + item.display_name} disabled={busy}
                  onClick={() => run(() => skillsApi.download(item))}><Download size={14}/></Button>
                {item.origin !== "builtin" && <Button size="sm" variant="ghost" className="text-danger" disabled={busy} onClick={() => {
                  if (window.confirm("确定删除「" + item.display_name + "」及其历史版本？")) void run(async () => {
                    await skillsApi.remove(item); onUnavailable(item.id); await refresh();
                  });
                }}>删除</Button>}
              </div>
            </article>)}
          </div>
        </div>}
      </div>
    </DialogContent>
  </Dialog>;
}
