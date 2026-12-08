import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { skillsApi, skillKey, type Definition, type Skill } from "@/api/skills";

export const empty: Definition = {
  name: "", display_name: "", description: "", role: "", instructions: "", category: "自定义",
  triggers: [], examples: [], tools: [], version: "1.0", auto_select: false,
};

export const field = "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground outline-none focus:border-border-strong focus:ring-2 focus:ring-foreground/5";
const label = "flex flex-col gap-1.5 text-xs font-medium text-foreground-secondary";
export type EditorState = { draft: Definition; existing?: Skill; imported?: boolean; warnings?: string[] };

interface Props {
  state: EditorState;
  busy: boolean;
  onSave: (draft: Definition) => void;
  onCancel: () => void;
}

export function SkillEditor({state, busy, onSave, onCancel}: Props) {
  const { existing, imported, warnings } = state;
  const [form, set] = React.useState(state.draft);
  const [triggers, setTriggers] = React.useState(form.triggers.join("，"));
  const [examples, setExamples] = React.useState(form.examples.join("\n"));
  const [markdown, setMarkdown] = React.useState<string>();
  const [problem, setProblem] = React.useState("");
  const [parsing, setParsing] = React.useState(false);
  const tools = useQuery({queryKey: [...skillKey(), "tools"], queryFn: skillsApi.tools});
  const versions = useQuery({
    queryKey: [...skillKey(), "history", existing?.id, existing?.revision],
    queryFn: () => skillsApi.versions(existing!.id), enabled: !!existing,
  });
  const update = (patch: Partial<Definition>) => set(prev => ({...prev, ...patch}));
  function restore(revision: number) {
    const old = versions.data?.find(v => v.revision === revision)?.definition;
    if (old && window.confirm("用历史内容替换当前草稿？保存后将生成新版本。")) {
      set(old);
      setTriggers(old.triggers.join("，"));
      setExamples(old.examples.join("\n"));
    }
  }
  const split = (value: string, separator: RegExp) => value.split(separator).map(x => x.trim()).filter(Boolean);
  const values = () => ({...form, triggers: split(triggers, /[,，\n]/), examples: split(examples, /\n/)});
  const showMarkdown = () => {
    const {instructions, ...fields} = values();
    const header = Object.entries(fields).map(([k,v]) => k + ": " + JSON.stringify(v)).join("\n");
    setMarkdown("---\n" + header + "\n---\n\n" + instructions);
    setProblem("");
  };
  async function applySource() {
    if (!markdown || parsing) return;
    setParsing(true);
    try {
      const {draft, warnings} = await skillsApi.preview(markdown);
      if (warnings.length && !window.confirm(warnings.join("\n") + "\n仍要应用到表单？")) return;
      const next = {...empty, ...draft};
      set(next);
      setTriggers(next.triggers.join("，"));
      setExamples(next.examples.join("\n"));
      setMarkdown(undefined);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "无法解析 Markdown");
    } finally { setParsing(false); }
  }
  if (markdown !== undefined) return <div className="space-y-3">
    <p className="text-xs text-muted-foreground">编辑 SKILL.md 后回到表单确认。应用源码会关闭自动匹配，可在确认后重新开启。</p>
    <textarea className={field + " font-mono text-xs leading-5"} aria-label="SKILL.md 源码" rows={17}
      disabled={parsing} value={markdown} onChange={e => setMarkdown(e.target.value)}/>
    {problem && <p role="alert" className="text-xs text-danger">{problem}</p>}
    <div className="flex justify-end gap-2">
      <Button variant="ghost" disabled={parsing} onClick={() => setMarkdown(undefined)}>取消源码修改</Button>
      <Button disabled={parsing || !markdown.trim()} onClick={applySource}>应用到表单</Button>
    </div>
  </div>;
  return <form className="space-y-4" onSubmit={e => {
    e.preventDefault();
    onSave(values());
  }}>
    {warnings?.length ? <div className="rounded-lg bg-warning-soft p-3 text-xs leading-5 text-warning">
      {warnings.map((w, i) => <p key={i}>{w}</p>)}
    </div> : null}
    <div className="grid gap-3 sm:grid-cols-2">
      <label className={label}>技能名称
        <input required maxLength={100} className={field} placeholder="如 女装竞品拆解" value={form.display_name}
          onChange={e => update({display_name:e.target.value})}/></label>
      <label className={label}>角色身份
        <input required maxLength={100} className={field} placeholder="如 女装品类策略分析师" value={form.role}
          onChange={e => update({role:e.target.value})}/></label>
      <label className={label}>唯一标识
        <input required pattern="[a-z0-9]+(-[a-z0-9]+)*" maxLength={64} className={field}
          title="小写英文字母、数字和连字符" placeholder="apparel-review" value={form.name}
          onChange={e => update({name:e.target.value})}/></label>
      <div className="flex gap-2">
        <label className={label + " flex-1"}>分类<input required maxLength={100} className={field} value={form.category}
          onChange={e => update({category:e.target.value})}/></label>
        <label className={label + " w-24"}>版本<input required maxLength={100} className={field} value={form.version}
          onChange={e => update({version:e.target.value})}/></label>
      </div>
    </div>
    <label className={label}>适用场景
      <textarea required rows={2} maxLength={600} className={field} placeholder="描述这个角色擅长解决什么问题，什么时候使用"
        value={form.description} onChange={e => update({description:e.target.value})}/></label>
    <label className={label}>工作方法 · Markdown
      <textarea required rows={7} maxLength={16000} className={field + " leading-6"} value={form.instructions}
        placeholder="写出分析步骤、依据哪些资料、如何处理缺失数据，以及期望的输出格式。"
        onChange={e => update({instructions:e.target.value})}/></label>
    <label className={label}>触发短语 · 用逗号分隔
      <input className={field} placeholder="女装竞品，连衣裙拆解" value={triggers} onChange={e => setTriggers(e.target.value)}/></label>
    <label className={label}>示例问题 · 每行一条
      <textarea rows={2} className={field} value={examples} onChange={e => setExamples(e.target.value)}/></label>
    <details className="rounded-lg border border-border p-3 text-xs">
      <summary className="cursor-pointer">本地只读工具 · 已选 {form.tools.length} 项</summary>
      <p className="my-2 text-muted-foreground">不选工具时仅参考对话与附加资料。角色无法授权外部查询或付费操作。</p>
      {tools.isError && <p role="alert">无法获取工具列表，请稍后重新打开。</p>}
      {Object.entries(tools.data ?? {}).map(([name, description]) =>
        <label key={name} className="flex items-start gap-2 py-1.5 leading-5">
          <input type="checkbox" className="mt-1" checked={form.tools.includes(name)} onChange={e =>
            update({tools:e.target.checked ? [...form.tools, name] : form.tools.filter(t => t !== name)})}/>
          <span>{description} <span className="text-muted-foreground">{name}</span></span>
        </label>)}
    </details>
    <label className="flex items-center gap-2 text-xs">
      <input type="checkbox" disabled={imported} checked={form.auto_select} onChange={e => update({auto_select:e.target.checked})}/>
      {imported ? "导入后默认为手动使用，可在技能中心开启自动匹配" : "允许助手自动匹配这个角色"}
    </label>
    {versions.data?.length ? <label className={label}>恢复历史草稿
      <select className={field} value="" onChange={e => restore(Number(e.target.value))}>
        <option value="">选择历史修订</option>
        {versions.data.map(v => <option value={v.revision} key={v.revision}>修订 {v.revision} · {v.definition.display_name}</option>)}
      </select></label> : null}
    <div className="sticky bottom-0 flex justify-end gap-2 border-t border-border bg-surface py-3">
      <Button type="button" variant="ghost" className="mr-auto" disabled={busy} onClick={showMarkdown}>编辑 SKILL.md</Button>
      <Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>返回</Button>
      <Button type="submit" disabled={busy}>{busy ? "正在保存…" : "保存技能"}</Button>
    </div>
  </form>;
}
