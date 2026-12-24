import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiFetch, getStoredUser } from "@/api/client";
import { Button } from "@/components/ui/button";

type Version = {
  version: number; price: number; before: number; days: number; status: string;
  budget: number; loss_limit: number; baseline: number; orders?: number; spent?: number;
  loss?: number; effective?: string; restored?: string; gap?: string;
  proposed: string; receipt: string; history: string[];
};
type Trial = {
  case_id: number; sku: string; day: string; through: string;
  conversation: string | null; linked: boolean; versions: Version[];
};

function TrialActions({ task }: { task: Trial }) {
  if (!task.conversation || getStoredUser()?.username !== "admin") return null;
  const current = task.versions[0];
  const target = "#" + task.case_id + " v" + current?.version;
  const actions: [string, string][] = [];
  if (!current) {
    if (task.linked) actions.push(["提出调价方案", "提出调价方案"]);
    else actions.push(["分析竞品", "分析竞品"], ["关联模拟竞品 A", "确认关联模拟竞品 A #" + task.case_id]);
  } else if (["待批准", "已拒绝"].includes(current.status)) {
    if (current.status === "待批准") {
      actions.push(["批准 " + current.price + " 元", "批准模拟调价 " + target], ["拒绝", "拒绝模拟调价 " + target]);
    }
    const price = current.price === 72 ? 73 : 72;
    actions.push(["修订为 " + price + " 元", "修订模拟调价 " + target + " 为" + price + "元"]);
  } else if (["观察中", "已批准"].includes(current.status)) {
    actions.push(["停止试价", "停止模拟调价 " + target]);
  }
  if (!actions.length) return null;
  return <div className="flex flex-wrap items-center gap-2">
    {actions.map(([label, draft]) => (
      <Button key={label} asChild size="sm" variant="outline">
        <Link to="/assistant" state={{ investigation: task.conversation, draft }}>{label}草稿</Link>
      </Button>
    ))}
    <span className="text-xs text-muted-foreground">仅填写草稿，核对并发送后才会处理。</span>
  </div>;
}

function TrialCard({ task }: { task: Trial }) {
  const current = task.versions[0];
  const paused = current?.gap && ["观察中", "已批准"].includes(current.status);
  const attention = paused || current?.status === "冲突";
  return (
    <article className="space-y-3 rounded-xl border border-border-subtle bg-surface p-4 text-sm md:p-5">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">#{task.case_id} · {task.sku} · {task.day} 掉单调查</h3>
        {task.conversation && <Button asChild variant="outline" size="sm">
          <Link to="/assistant" state={{ investigation: task.conversation }}>继续调查</Link>
        </Button>}
      </header>
      <p className="text-xs text-muted-foreground">截至 {task.through} · 京东真实价格与促销未核实，竞品报价、试价和经营结果均为模拟。</p>
      {!current && <p>{task.linked ? "已关联模拟竞品 A，可在调查中提出调价方案。" : "待核实掉单原因，可在调查中发送“分析竞品”。"}</p>}
      {current && <>
        <div role="status" className={attention ? "text-warning" : "text-foreground-secondary"}>
          {paused && <strong>缺报暂停 · 请在下次日结前补齐 {current.gap} 日报，将按批准价核对，超时停止。 </strong>}
          {current.receipt}
        </div>
        {task.versions.map((v, i) => (
          <details key={v.version} className="rounded-lg bg-surface-subtle px-3 py-2">
            <summary className="cursor-pointer font-medium leading-6">
              {i === 0 ? "当前" : "历史"} v{v.version} · {v.before} → {v.price} 元 · {i === 0 && paused ? "缺报暂停" : v.status}
              <span className="ml-2 inline-block text-xs text-muted-foreground">
                {v.orders == null ? "无已结算试价日" : "累计 " + v.orders + " 单 · 让利 " + v.spent + " 元"}
              </span>
            </summary>
            <div className="mt-2 space-y-2 border-t border-border-subtle pt-2 text-xs leading-5">
              <p>{v.proposed} 提案 · 观察 {v.days} 日 · 前三日 {v.baseline} 单
                {v.effective && " · 计划生效 " + v.effective}{v.restored && " · 已恢复 " + v.restored}</p>
              <p>让利上限 {v.budget} 元 · 同销量毛利损失 {v.loss ?? "未结算"}{v.loss != null && " 元"}，上限 {v.loss_limit} 元</p>
              <ol className="list-decimal space-y-1 pl-4 text-muted-foreground">
                {v.history.map((event, index) => <li key={index}>{event}</li>)}
                {v.history.at(-1) !== v.receipt && <li>{v.receipt}</li>}
              </ol>
            </div>
          </details>
        ))}
        <p className="text-xs text-muted-foreground">历史指令仅供查阅。审批请回到调查并核对当前版本。未执行的方案不能用于效果对照。</p>
      </>}
      <TrialActions task={task} />
    </article>
  );
}

export function TrialTasks() {
  const query = useQuery({
    queryKey: ["task-center", getStoredUser()?.username, "jd"],
    queryFn: ({ signal }) => apiFetch<Trial[]>("/api/business-tasks/jd", { signal }),
    gcTime: 0, retry: false,
    refetchInterval: ({ state }) => state.error || !state.data?.length ? false : 15000,
  });
  if (query.isError) return <Button variant="outline" onClick={() => void query.refetch()}>经营调查加载失败，重新读取</Button>;
  if (!query.data?.length) return null;
  return (
    <section aria-label="京东模拟店经营调查" className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">京东模拟店 · 经营调查</h2>
        <Button size="sm" variant="outline" disabled={query.isFetching} onClick={() => void query.refetch()}>刷新调查</Button>
      </div>
      {query.data.map(task => <TrialCard key={task.case_id} task={task} />)}
    </section>
  );
}
