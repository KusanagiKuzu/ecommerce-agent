import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, getStoredUser } from "@/api/client";
import { Button } from "@/components/ui/button";

type RecordItem = {
  case_id: number; sku: string; store: string; version: number; revision: number;
  action: string; approved: string; effective: string; restored: string;
  baseline: number; orders: number; spent: number; note: string; needs_review: boolean;
};

const url = "/api/business-tasks/jd/experience";

function Entry({ item }: { item: RecordItem }) {
  const [draft, setDraft] = useState<string | null>(null);
  const client = useQueryClient();
  const mutation = useMutation({
    retry: false,
    mutationFn: (note: string | null) => {
      const { case_id, version, revision } = item;
      const path = url + "/" + case_id;
      return note === null
        ? apiFetch(path + "?version=" + version + "&revision=" + revision, { method: "DELETE" })
        : apiFetch(path, { method: "PUT", body: JSON.stringify({ version, revision, note }) });
    },
    onSettled: async () => {
      await Promise.all(["task-center", "chat-history"].map(key => client.invalidateQueries({ queryKey: [key] })));
    },
  });
  return <article className="space-y-2 rounded-xl border border-border-subtle bg-surface p-4 text-sm">
    <h3 className="font-semibold">{item.store} · {item.sku} · #{item.case_id} v{item.version}</h3>
    <p>{item.approved} 批准{item.action}，{item.effective} 生效，{item.restored} 已退出。</p>
    <p>提案前三日 {item.baseline} 单，观察期 {item.orders} 单，投入 {item.spent} 元。前后变化不能证明因果。</p>
    {item.needs_review && <p role="status" className="text-warning">原账单已修订，旧意见暂停引用。请核对新数据后重新保存或撤回。</p>}
    <p className="whitespace-pre-wrap break-words text-foreground-secondary">个人复盘 · 第 {item.revision} 版　{item.note || "尚未填写"}</p>
    {draft !== null && <textarea aria-label="复盘意见" className="w-full rounded-lg border bg-surface p-2"
      value={draft} maxLength={240} rows={3} onChange={event => setDraft(event.target.value)} />}
    <div className="flex flex-wrap gap-2">
      {draft === null ? <>
        <Button size="sm" variant="outline" onClick={() => setDraft(item.note)}>{item.needs_review ? "复核意见" : "纠正经验"}</Button>
        <Button variant="ghost" size="sm" disabled={mutation.isPending} onClick={() => {
          if (window.confirm("撤回后将清除个人意见并停止引用该经验，原始审批与结算回执会保留。确认撤回？")) mutation.mutate(null);
        }}>撤回经验</Button>
      </> : <>
        <Button size="sm" disabled={!draft.trim() || mutation.isPending} onClick={() => mutation.mutate(draft.trim())}>保存意见</Button>
        <Button size="sm" variant="outline" onClick={() => setDraft(null)}>取消</Button>
      </>}
    </div>
    {mutation.isError && <p role="alert">未能更新，请刷新并核对当前版本。</p>}
  </article>;
}

export function Experience() {
  const query = useQuery({
    queryKey: ["task-center", getStoredUser()?.username, "jd-experience"],
    queryFn: ({ signal }) => apiFetch<RecordItem[]>(url, { signal }),
    retry: false, gcTime: 0, refetchOnWindowFocus: true,
    refetchInterval: ({ state }) => state.data?.length ? 15000 : false,
  });
  if (query.isError) return <Button variant="outline" onClick={() => void query.refetch()}>经营经验读取失败，重新读取</Button>;
  if (!query.data?.length) return null;
  return <section aria-label="经营经验" className="space-y-3">
    <h2 className="font-semibold">经营经验 · 模拟</h2>
    <p className="text-xs text-muted-foreground">仅限本人、本店和同一商品。个人意见不会自动变成经营策略，纠正不改动原始账单。</p>
    {query.data.map(item => <Entry key={item.case_id + "-" + item.revision} item={item} />)}
  </section>;
}
