import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiFetch, getStoredUser } from "@/api/client";
import { settingsApi } from "@/api/settings";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const base = "/api/tool-permissions";
const choices = { default: "跟随默认", allow: "允许", ask: "每次询问", deny: "拒绝" };
type Choice = keyof typeof choices;
type Rule = { tool: string; label: string; reason: string; version: string; default: Choice; connection_default?: Choice; preference?: Choice; proposed?: Choice };
type Pending = { id: string; label: string; conversation: string; reason: string; arguments: Record<string, string> };
const actions = { once_allow: "仅允许这一次", once_deny: "仅拒绝这一次", session_allow: "当前会话允许", session_deny: "当前会话拒绝", suggest: "提交调整建议" };

export function PendingApprovals() {
  const owner = getStoredUser()?.username;
  const query = useQuery({ queryKey: ["tool-approvals", owner], queryFn: () => apiFetch<Pending[]>(base + "/pending"),
    enabled: !!owner, refetchInterval: 1500, refetchOnWindowFocus: true });
  const first = query.data?.[0];
  return first ? <ApprovalCard key={first.id} row={first} refresh={() => void query.refetch()} /> : null;
}

function ApprovalCard({row, refresh}: {row: Pending; refresh: () => void}) {
  const [suggestion, setSuggestion] = useState("");
  const resolve = useMutation({ mutationFn: (action: string) => apiFetch(base + "/pending/" + row.id, {
    method: "POST", body: JSON.stringify({ action, suggestion }) }), onSettled: refresh });
  return <aside aria-label="工具审批" className="fixed bottom-5 right-5 z-50 max-h-[75vh] w-[min(26rem,92vw)] overflow-auto rounded-xl border bg-background p-4 shadow-lg">
    <h2 className="font-semibold">工具调用等待审批</h2>
    <p className="mt-2 break-words">{row.label}</p><p className="text-sm">{row.reason}</p>
    <small className="text-muted-foreground">会话 {row.conversation}</small>
    <dl className="my-2 text-sm">{Object.entries(row.arguments).map(([k,v]) => <div key={k}><dt className="inline">{k}　</dt><dd className="inline break-all">{v}</dd></div>)}</dl>
    <input aria-label="调整建议" placeholder="其他建议，例如只查近 7 天" maxLength={500} value={suggestion}
      onChange={e => setSuggestion(e.target.value)} className="w-full rounded border bg-background p-2 text-sm"/>
    <div className="mt-2 flex flex-wrap gap-2">{Object.entries(actions).map(([key,title]) =>
      <Button key={key} size="sm" variant="outline" disabled={resolve.isPending || (key === "suggest" && !suggestion.trim())}
        onClick={() => resolve.mutate(key)}>{title}</Button>)}</div>
    {resolve.error && <p role="alert">{resolve.error.message}</p>}
  </aside>;
}

export function PermissionSettings({close, initialConnection}: {close: () => void; initialConnection?:number}) {
  const user = getStoredUser()?.username;
  const qc = useQueryClient();
  const [connectionDefaults, setConnectionDefaults] = useState(false);
  const [connection, setConnection] = useState(initialConnection || 0);
  const [draftId, setDraftId] = useState(initialConnection || 0);
  const [edited, setEdited] = useState<Record<string, Choice>>({});
  const connections = useQuery({queryKey:["permission-connections", user], queryFn: settingsApi.listMcp});
  const catalog = useQuery({queryKey:["tool-permissions", user], queryFn: () => apiFetch<Rule[]>(base)});
  const draft = useQuery({queryKey:["permission-draft", user, draftId], enabled: !!draftId,
    retry:false, refetchOnWindowFocus:false, refetchOnMount:"always",
    queryFn: () => apiFetch<Rule[]>(base + "/draft/" + draftId, {method:"POST"})});
  const rows = draftId ? draft.data || [] : catalog.data || [];
  const save = useMutation({mutationFn: () => apiFetch(base + (connectionDefaults && draftId ? "?connection_defaults=true" : ""), {method:"PUT", body:JSON.stringify(rows
    .filter(r => draftId || edited[r.tool] !== undefined)
    .map(r => ({tool:r.tool, version:r.version, decision:edited[r.tool] ?? r.proposed ?? r.preference ?? "default"})))}),
    onSuccess: () => {void qc.invalidateQueries({queryKey:["tool-permissions", user]}); close();}});
  return <Dialog open onOpenChange={open => {if(!open) close();}}><DialogContent className="max-h-[85vh] max-w-2xl overflow-auto">
    <DialogHeader><DialogTitle>{draftId ? "审核 MCP 权限草案" : "助手工具权限"}</DialogTitle></DialogHeader>
    <p className="text-sm">{connectionDefaults ? "保存后，此连接的规则将对所有用户生效。" : "保存后对你的所有对话生效。单次和当前会话的授权可在调用时决定。"}</p>
    <div className="flex gap-2"><select aria-label="MCP 连接" className="min-w-0 flex-1 rounded border bg-background p-2"
      value={connection} onChange={e => setConnection(Number(e.target.value))}><option value={0}>选择 MCP 连接</option>
      {connections.data?.filter(c=>c.enabled).map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select>
      <Button disabled={!connection || draft.isFetching} onClick={() => {setEdited({}); if(draftId===connection) void draft.refetch(); else setDraftId(connection);}}>分析工具</Button></div>
    {draftId > 0 && getStoredUser()?.role === "admin" && <label className="flex gap-2 text-sm"><input type="checkbox"
      checked={connectionDefaults} onChange={e=>setConnectionDefaults(e.target.checked)}/>设为此连接所有用户的默认规则</label>}
    {draft.isFetching && <p role="status">正在读取工具定义并生成权限草案…</p>}
    {rows.map(r => <label key={r.tool} className="flex items-center justify-between gap-3 border-b py-2">
      <span className="min-w-0 break-words text-sm"><strong>{r.label}</strong><br/>{r.reason} · 默认{choices[r.default]}{r.connection_default && " · 连接规则：" + choices[r.connection_default]}</span>
      <select className="rounded border bg-background p-1" value={edited[r.tool] ?? r.proposed ?? r.preference ?? "default"}
        onChange={e => setEdited({...edited,[r.tool]:e.target.value as Choice})}>
        {Object.entries(choices).map(([v,label])=><option key={v} value={v} disabled={r.default==="deny" && ["ask","allow"].includes(v)}>{label}</option>)}</select></label>)}
    {(draft.error || catalog.error || save.error || connections.error) && <p role="alert">{(draft.error || catalog.error || save.error || connections.error)?.message}</p>}
    <Button disabled={save.isPending || draft.isFetching || !!draft.error || !rows.length} onClick={()=>save.mutate()}>保存权限</Button>
  </DialogContent></Dialog>;
}

export function PermissionsButton() {
  const [open, setOpen] = useState(false);
  return <><button type="button" className="text-xs text-muted-foreground" onClick={()=>setOpen(true)}>工具权限</button>
    {open && <PermissionSettings close={()=>setOpen(false)}/>}</>;
}
