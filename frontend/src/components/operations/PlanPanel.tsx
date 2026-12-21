import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, getStoredUser } from "@/api/client";
import { plansApi, type BusinessPlan, type PlanAction, type PlanCommand, type PlanEvidence, type PlanRound, type PlanScope } from "@/api/businessPlans";
import type { Investigation } from "@/api/investigations";
import { Button } from "@/components/ui/button";
import { formatPct } from "@/lib/utils";
import { Comparison } from "./AdReview";

const states = {
  waiting_scope: "待选择广告范围",
  ready: "等待执行", running: "执行中", waiting_approval: "待你批准", waiting_review: "等待复查",
  paused: "已暂停", cancelled: "已取消", denied: "已拒绝", blocked: "需人工处理", completed: "已完成",
};
const actions = {
  renew: "更新审批请求",
  approve: "批准查询与复查", deny: "拒绝", pause: "暂停", resume: "继续执行", retry: "重新尝试", cancel: "取消计划",
};
const tools = { orders: "经营订单", attribution: "广告归因", assess: "综合评估", review: "自动复查" };
const steps: Record<string, string> = { pending: "待执行", ...states };
const objective = "核对推广费变化时订单是否保持";
const field = "min-w-0 rounded-lg border border-border bg-surface px-2 py-1.5";

function time(value: string) {
  return new Date(value).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}

function Periods({ task, days }: { task: Investigation; days: number }) {
  const offset = (n: number) => new Date(Date.parse(task.date) + n * 86400000).toISOString().slice(0, 10);
  return (
    <p className="flex flex-wrap gap-x-4 text-xs leading-5 tabular-nums text-muted-foreground">
      <span>基准期 {offset(-days)} 至 {offset(-1)}</span>
      <span>观察期 {task.date} 至 {offset(days - 1)}</span>
    </p>
  );
}

function Evidence({ orders, attribution }: PlanEvidence) {
  const { previous, current, scope } = attribution ?? {};
  const sales = orders?.baseline && orders.current ? [orders.baseline, orders.current] : [];
  const ads = previous && current ? [previous, current] : [];
  const percentage = (v: string | null) => v == null ? "—" : formatPct(Number(v));
  const rows = [
    ["经营总订单", ...sales.map((p) => p.orders)],
    ["推广费占比", ...sales.map((p) => <>{percentage(p.spend_share)}<small className="block text-muted-foreground">{p.ad_spend} / {p.sales}</small></>)],
    ["广告归因订单", ...ads.map((p) => p.missing_days.length ? "缺日" : p.metrics.conversion.numerator)],
    ["广告 ACOS", ...ads.map((p) => p.missing_days.length ? "缺日" : percentage(p.metrics.acos.value))],
  ];
  return (
    <div className="space-y-2 text-xs">
      {orders?.reason && <p className="text-warning">{orders.reason} {orders.missing_days?.join("、")}</p>}
      {attribution?.reason && <p className="text-warning">{attribution.reason}</p>}
      {(sales.length > 0 || ads.length > 0) && (
        <table className="w-full table-fixed tabular-nums">
          <thead className="bg-surface-subtle text-right">
            <tr><th className="p-2 text-left">指标</th><th className="p-2">基准期</th><th className="p-2">观察期</th></tr>
          </thead>
          <tbody className="divide-y divide-border-subtle">
            {rows.map(([name, ...values]) => values.length > 0 && (
              <tr key={String(name)}>
                <th className="p-2 text-left font-medium">{name}</th>
                {values.map((value, i) => <td className="p-2 text-right" key={i}>{value}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!!sales.length && <p className="text-muted-foreground">推广费占比按推广费 / 总销售额计算，经营日报未注明币种。</p>}
      {!!orders?.sources.length && (
        <details>
          <summary className="cursor-pointer">经营日报 · {orders.captured_day} 采集 · {orders.sources.length} 天</summary>
          {orders.sources.map((row) => (
            <p key={row.id} className="border-t border-border-subtle py-1 tabular-nums">
              {row.day} · #{row.id} · 总订单 {row.orders ?? "—"} · 推广费 {row.ad_spend ?? "—"} · 销售额 {row.sales ?? "—"}
            </p>
          ))}
        </details>
      )}
      {ads.some((p) => p.pending_days.length > 0) && <p className="text-warning">归因窗口未满，广告指标为暂估。</p>}
      {previous && current && scope && (
        <details>
          <summary className="cursor-pointer">归因口径与批次 · {scope.campaign} · {scope.window_days} 天</summary>
          <p className="my-2">{scope.account} · {scope.site} · {scope.ad_type} · {scope.timezone}</p>
          <Comparison previous={previous} current={current} currency={scope.currency} snapshot />
        </details>
      )}
    </div>
  );
}

function Findings({ plan }: { plan: PlanRound }) {
  const first = plan.steps.find((s) => s.tool === "orders")?.result;
  const attribution = plan.steps.find((s) => s.tool === "attribution")?.result;
  const assessment = plan.steps.find((s) => s.tool === "assess");
  const review = plan.steps.find((s) => s.tool === "review");
  const summary = assessment?.tool === "assess" && assessment.result?.summary;
  const latest = review?.tool === "review" && review.result;
  const original = (
    <div className="space-y-2">
      {summary && <p className="font-medium">{summary}</p>}
      <Evidence orders={first ?? undefined} attribution={attribution ?? undefined} />
    </div>
  );
  return latest ? (
    <>
      <p className="font-medium">复查 · {latest.summary}</p>
      <Evidence orders={latest.orders} attribution={latest.attribution} />
      <details>
        <summary className="cursor-pointer py-1 text-xs">查看首次评估与原始依据</summary>
        {original}
      </details>
    </>
  ) : original;
}

interface Controls {
  plan: BusinessPlan;
  busy: boolean;
  submit: (command: PlanCommand) => void;
}

function ScopeSummary({ scope }: { scope: PlanScope }) {
  return (
    <span className="block min-w-0 text-xs leading-5 [overflow-wrap:anywhere]">
      <strong>账户 {scope.account} · 活动 {scope.campaign}</strong>
      <span className="block text-muted-foreground">
        {scope.store} · {scope.platform} · {scope.level === "product" ? "商品" : scope.level} {scope.object_id} · {scope.site} · {scope.ad_type}
        {" · "}{scope.currency} · {scope.timezone} · {scope.window_days} 天归因
      </span>
    </span>
  );
}

function ScopeChooser({ plan, busy, submit }: Controls) {
  const [selected, setSelected] = useState("");
  const candidate = plan.candidates.find(c => c.id === selected);
  return (
    <fieldset className="min-w-0 space-y-2" disabled={busy}>
      <legend className="text-sm font-medium">请选择一个广告范围</legend>
      <p className="text-xs text-muted-foreground">同一商品匹配到多个范围。选定后需重新审批，系统只核对选中的广告数据。</p>
      <div className="max-h-64 divide-y divide-border-subtle overflow-y-auto">
        {plan.candidates.map(({ id, scope }) => (
          <label key={id} className="flex cursor-pointer items-start gap-2 p-2 hover:bg-surface-subtle">
            <input type="radio" name="ad-scope" className="mt-1 shrink-0" value={id}
              checked={id === selected} onChange={() => setSelected(id)} />
            <ScopeSummary scope={scope} />
          </label>
        ))}
      </div>
      <Button size="sm" type="button" disabled={!candidate || busy}
        onClick={() => candidate && submit({ version: plan.version, candidate_id: candidate.id })}>
        选定范围并申请审批
      </Button>
    </fieldset>
  );
}

function ExtendObservation({ plan, task, busy, submit }: Controls & { task: Investigation }) {
  const [days, setDays] = useState(String(Math.min(30, plan.days * 2)));
  const valid = Number.isInteger(+days) && +days > plan.days && +days <= 30;
  return (
    <details className="space-y-2 text-xs">
      <summary className="cursor-pointer py-1 text-sm font-medium">延长观察期</summary>
      <p>新一轮从原告警日开始，基准期与观察期等长重算，保留本轮证据。提交后需重新批准。</p>
      {plan.status === "waiting_review" && <p className="text-warning">提交后将停止本轮自动复查。</p>}
      <label className="flex flex-wrap items-center gap-2">
        延长至每期天数（{plan.days + 1}–30）
        <input type="number" className={field} min={plan.days + 1} max={30} required
          value={days} onChange={event => setDays(event.target.value)} />
      </label>
      {valid && <Periods task={task} days={+days} />}
      <Button size="sm" type="button" disabled={busy || !valid}
        onClick={() => submit({ version: plan.version, days: +days })}>
        创建第 {plan.round + 1} 轮并申请审批
      </Button>
    </details>
  );
}

function PlanProgress({ plan, task, busy, submit }: Controls & { task: Investigation }) {
  const closed = ["completed", "ignored"].includes(task.status);
  function act(action: PlanAction) {
    if (action === "cancel" && !window.confirm("取消后将停止后续步骤，不能恢复。确定取消计划？")) return;
    submit({ action, version: plan.version });
  }
  return (
    <>
      <p>第 {plan.round} 轮 · {plan.goal}</p>
      <p className="text-xs">评估条件 · {plan.objective}</p>
      <Periods task={task} days={plan.days} />
      {plan.ad_scope && <ScopeSummary scope={plan.ad_scope} />}
      <Findings plan={plan} />
      <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {plan.steps.map((step, index) => (
          <li key={step.tool} className="border-l-2 border-border pl-2 text-xs">
            {index + 1}. {tools[step.tool]}
            <div className="mt-1 text-muted-foreground">
              {steps[step.status] ?? step.status}{step.attempts > 0 && ` · ${step.attempts} 次`}
            </div>
          </li>
        ))}
      </ol>
      <div className="space-y-1 rounded-lg bg-surface-subtle p-3 text-xs leading-5" aria-live="polite">
        <p>{plan.actions.includes("renew") ? "审批请求已过期。更新后仍需单独批准，当前不会执行查询。" : plan.events.at(-1)?.message}</p>
        {plan.wake_at && plan.status === "waiting_review" && <p>下次唤醒（北京时间） {time(plan.wake_at)}</p>}
        {plan.actions.includes("approve") && (
          <p>仅允许读取 {task.store} · {task.sku} 上述两期的订单、销售额、推广费及广告归因，并自动复查。缺数时每天重查。授权至观察期结束或批准之日中较晚者的 7 天后。不会修改投放。</p>
        )}
      </div>
      {closed && (plan.actions.length > 0 || plan.can_extend) && (
        <p className="text-xs text-warning">调查已关闭。如需继续计划，请先重新开启调查。</p>
      )}
      {!closed && plan.status === "waiting_scope" && (
        <ScopeChooser key={plan.version} plan={plan} busy={busy} submit={submit} />
      )}
      <div className="flex flex-wrap gap-2">
        {plan.actions.map((action) => (
          <Button key={action} size="sm" disabled={busy || (closed && !["cancel", "deny"].includes(action))} onClick={() => act(action)}
            variant={action === "cancel" ? "ghost" : action === "pause" || action === "deny" ? "outline" : "default"}>
            {actions[action]}
          </Button>
        ))}
      </div>
      {!closed && plan.can_extend && plan.days < 30 && (
        <ExtendObservation key={plan.version} plan={plan} task={task} busy={busy} submit={submit} />
      )}
      {plan.history.map(previous => (
        <details className="space-y-2 border-t border-border-subtle pt-2" key={previous.round}>
          <summary className="cursor-pointer text-xs">第 {previous.round} 轮历史证据 · 每期 {previous.days} 天</summary>
          <Periods task={task} days={previous.days} />
          {previous.ad_scope && <ScopeSummary scope={previous.ad_scope} />}
          <Findings plan={previous} />
        </details>
      ))}
      <details className="text-xs">
        <summary className="cursor-pointer">执行与审批记录 · {plan.owner} 发起</summary>
        <ol className="mt-2 space-y-2">
          {plan.events.map((event) => (
            <li className="flex flex-wrap justify-between gap-1" key={event.version}>
              <span>{event.actor} · {event.message}</span>
              <time className="text-muted-foreground">{time(event.created_at)} 北京时间</time>
            </li>
          ))}
        </ol>
      </details>
    </>
  );
}

export function PlanPanel({ task }: { task: Investigation }) {
  const [goal, setGoal] = useState(objective);
  const [days, setDays] = useState("7");
  const [editing, setEditing] = useState<number | null>(null);
  const client = useQueryClient();
  const queryKey = ["business-plan", getStoredUser()?.username, task.id];
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => plansApi.read(task.id, signal),
    gcTime: 0,
    retry: false,
    refetchInterval: ({ state }) => {
      if (state.error || !state.data) return false;
      if (state.data.actions.includes("approve")) return 30_000;
      return ["running", "ready"].includes(state.data.status) ? 2000 : state.data.status === "waiting_review" ? 30000 : false;
    },
  });
  const command = useMutation({
    mutationFn: (body: PlanCommand) => plansApi.submit(task.id, body),
    retry: false,
    onSuccess: async (plan) => {
      setEditing(null);
      await client.cancelQueries({ queryKey });
      client.setQueryData(queryKey, plan);
      void client.invalidateQueries({ queryKey: ["task-center"] });
    },
  });
  const error = query.error ?? command.error;
  const plan = query.data;
  const valid = Number.isInteger(+days) && +days >= 1 && +days <= 30;
  return (
    <section className="space-y-3 border-b border-border-subtle py-4">
      <h4 className="flex flex-wrap justify-between gap-1 font-semibold">
        广告调查计划 · #{task.id}
        <span role="status">{plan && !error ? (plan.actions.includes("renew") ? "审批请求过期" : states[plan.status]) : null}</span>
      </h4>
      {error ? (
        <div role="alert" className="space-y-2">
          <p className="text-danger">{error instanceof ApiError ? error.message : "连接中断，请刷新确认最新进度。"}</p>
          <Button size="sm" variant="outline" onClick={() => { command.reset(); query.refetch(); }}>刷新计划</Button>
        </div>
      ) : query.isPending ? <p role="status">正在加载计划…</p> : plan && editing !== plan.version ? (
        <>
          <PlanProgress plan={plan} task={task} busy={command.isPending} submit={command.mutate} />
          {plan.status === "waiting_approval" && plan.round === 1 && !plan.ad_scope &&
            !["completed", "ignored"].includes(task.status) && plan.steps.every(s => !s.attempts && !s.result) && (
            <Button size="sm" variant="outline" disabled={command.isPending} onClick={() => {
              setGoal(plan.goal); setDays(String(plan.days)); setEditing(plan.version);
            }}>修改目标说明与天数</Button>
          )}
        </>
      ) : task.status === "ignored" || task.status === "completed" ? (
        <p>重新开启调查后可发起计划。</p>
      ) : (
        <form className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          if (!command.isPending && goal.trim() && valid) command.mutate({ goal: goal.trim(), days: +days, version: plan?.version });
        }}>
          <p>核对费用变化时订单是否保持。批准后后台自动执行，关闭页面也会按期复查。</p>
          <div className="flex flex-wrap items-end gap-3">
            <label className="grid min-w-0 flex-auto gap-1 text-xs">目标说明
              <input className={field} required maxLength={300} value={goal} onChange={(e) => setGoal(e.target.value)} />
            </label>
            <label className="grid gap-1 text-xs">每期天数（1–30）
              <input className={field} type="number" min={1} max={30} required value={days} onChange={(e) => setDays(e.target.value)} />
            </label>
            <Button size="sm" type="submit" disabled={command.isPending || !goal.trim() || !valid}>{plan ? "保存并重新审批" : "生成调查计划"}</Button>
            {plan && <Button size="sm" type="button" variant="ghost" onClick={() => setEditing(null)}>放弃修改</Button>}
          </div>
          {valid && <Periods task={task} days={+days} />}
        </form>
      )}
    </section>
  );
}
