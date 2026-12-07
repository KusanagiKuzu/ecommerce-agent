import * as React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  Eye,
  EyeOff,
  Lock,
  Moon,
  Sparkles,
  Sun,
  User,
} from "lucide-react";
import { apiFetch, saveAuth } from "@/api/client";
import { Button } from "@/components/ui/button";

const PREVIEW_ROWS = [
  {
    sku: "便携制冷小风扇-Pro",
    channel: "天猫",
    metric: "退款率 36.0%",
    status: "需排查",
    tone: "text-rose-400 bg-rose-500/10 border-rose-500/20",
  },
  {
    sku: "无雾静音加湿器",
    channel: "京东",
    metric: "可售 0.2 天",
    status: "待补货",
    tone: "text-amber-300 bg-amber-500/10 border-amber-500/20",
  },
  {
    sku: "护眼折叠台灯",
    channel: "天猫",
    metric: "日销 +18.4%",
    status: "健康",
    tone: "text-emerald-400 bg-emerald-500/10 border-emerald-500/20",
  },
];

export function LoginPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [theme, setTheme] = React.useState<"light" | "dark">(() =>
    document.documentElement.classList.contains("dark") ? "dark" : "light",
  );
  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.classList.toggle("dark", next === "dark");
    try {
      localStorage.setItem("app_theme", next);
    } catch {
      // ignore storage quota errors
    }
  };

  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [showPassword, setShowPassword] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<{
        access_token: string;
        username: string;
        display_name: string;
        role: string;
      }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), password }),
      });
      saveAuth(res);
      const redirect = searchParams.get("redirect");
      navigate(redirect && redirect.startsWith("/") ? redirect : "/", {
        replace: true,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败，请检查账号密码");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-screen bg-canvas text-foreground lg:grid-cols-2">
      {/* Left Pane: Borderless Open-Canvas Sign-In (Clay / WRITER pattern) */}
      <div className="flex flex-col justify-between px-6 py-6 sm:px-10 sm:py-8">
        {/* Top Brand + Theme Toggle */}
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-foreground text-xs font-bold text-canvas">
              E
            </span>
            <span className="text-[14px] font-semibold tracking-tight text-foreground">
              电商运营台
            </span>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground cursor-pointer"
            title={theme === "dark" ? "切换浅色模式" : "切换深色模式"}
            aria-label="切换主题"
          >
            {theme === "dark" ? (
              <Sun className="h-4 w-4" />
            ) : (
              <Moon className="h-4 w-4" />
            )}
          </button>
        </header>

        {/* Centered Open Form (Zero Card Box) */}
        <main className="mx-auto my-auto w-full max-w-[360px] py-12">
          <div className="mb-8">
            <h1 className="text-[26px] font-semibold tracking-tight text-foreground">
              欢迎回到工作台
            </h1>
            <p className="mt-2 text-[13.5px] leading-relaxed text-muted-foreground">
              登录团队账号，查看每日经营财务、竞品异动与 AI 运营诊断。
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="login-username"
                className="text-xs font-medium text-foreground-secondary"
              >
                用户名
              </label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
                <input
                  id="login-username"
                  type="text"
                  required
                  autoFocus
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="请输入用户名"
                  className="h-10 w-full rounded-lg border border-border bg-surface pl-9 pr-3 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground/70 focus:border-foreground"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="login-password"
                className="text-xs font-medium text-foreground-secondary"
              >
                密码
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="请输入密码"
                  className="h-10 w-full rounded-lg border border-border bg-surface pl-9 pr-10 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground/70 focus:border-foreground"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute right-2.5 top-2.5 rounded p-0.5 text-muted-foreground hover:text-foreground cursor-pointer"
                  aria-label={showPassword ? "隐藏密码" : "显示密码"}
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
            </div>

            {error && (
              <div className="rounded-lg border border-danger-border bg-danger-soft px-3 py-2 text-xs text-danger">
                {error}
              </div>
            )}

            <Button
              type="submit"
              className="mt-2 h-10 w-full justify-center gap-2 text-sm font-medium"
              disabled={busy}
            >
              {busy ? "正在验证…" : "登录工作台"}
              {!busy && <ArrowRight className="h-4 w-4" />}
            </Button>
          </form>
        </main>

        {/* Subtle Bottom Meta */}
        <footer className="flex items-center justify-between text-[11.5px] text-muted-foreground">
          <span>本地私有化部署 · 数据隔离保护</span>
          <span className="font-mono">v2.0</span>
        </footer>
      </div>

      {/* Right Pane: Editorial Dark Product Showcase (WRITER Agent + Clay table pattern) */}
      <aside className="relative hidden overflow-hidden bg-[#0B0C0E] p-10 text-white lg:flex lg:flex-col lg:justify-between xl:p-14">
        {/* Subtle Ambient Glow + Fine Grid */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-40"
          style={{
            backgroundImage:
              "radial-gradient(600px circle at 80% 15%, rgba(255,255,255,0.09), transparent 60%), linear-gradient(to right, rgba(255,255,255,0.03) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.03) 1px, transparent 1px)",
            backgroundSize: "100% 100%, 40px 40px, 40px 40px",
          }}
        />

        {/* Top Kicker */}
        <div className="relative z-10 flex items-center gap-2 text-[11px] font-medium tracking-[0.14em] uppercase text-zinc-400">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
          E-Commerce Operations Agent
        </div>

        {/* Center Editorial Copy + Live Product Preview */}
        <div className="relative z-10 my-auto max-w-[520px] space-y-7 py-8">
          <div className="space-y-3">
            <h2 className="text-[28px] font-semibold leading-[1.25] tracking-tight text-white xl:text-[32px]">
              经营财务、竞品追踪与 AI 决策，收拢于同一工作台
            </h2>
            <p className="text-[13.5px] leading-relaxed text-zinc-400">
              自动核对多平台日报毛利与保本 ROI，接入外部 MCP 实时取数，用可追溯的数据证据驱动每日运营动作。
            </p>
          </div>

          {/* Agent Prompt Preview Bar (WRITER Agent cue) */}
          <div className="rounded-xl border border-white/10 bg-white/[0.04] p-3.5 backdrop-blur-sm">
            <div className="flex items-start gap-2.5">
              <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-white/10 text-zinc-200">
                <Sparkles className="h-3.5 w-3.5" />
              </span>
              <div className="min-w-0 flex-1 space-y-2">
                <p className="text-[12.5px] leading-relaxed text-zinc-200">
                  「诊断近 7 天天猫与抖音保本 ROI 异常 SKU，并核对竞品调价与评论痛点」
                </p>
                <div className="flex items-center gap-2 text-[11px] text-zinc-400">
                  <span className="rounded bg-white/10 px-1.5 py-0.5 font-medium text-zinc-200">
                    多智能体协同
                  </span>
                  <span>已挂载日报财务 · KlearData MCP · 业务知识库</span>
                </div>
              </div>
            </div>
          </div>

          {/* Mini Operations Table Preview (Clay cue) */}
          <div className="overflow-hidden rounded-xl border border-white/10 bg-[#121317]">
            {/* 3-col hairline KPI strip */}
            <div className="grid grid-cols-3 divide-x divide-white/10 border-b border-white/10 px-4 py-3.5">
              <div className="pr-3">
                <div className="text-[11px] text-zinc-400">全店销售额</div>
                <div className="mt-1 text-base font-semibold tabular-nums text-white">
                  ¥39,340
                </div>
              </div>
              <div className="px-3">
                <div className="text-[11px] text-zinc-400">综合毛利率</div>
                <div className="mt-1 text-base font-semibold tabular-nums text-emerald-400">
                  42.6%
                </div>
              </div>
              <div className="pl-3">
                <div className="text-[11px] text-zinc-400">保本 ROI</div>
                <div className="mt-1 text-base font-semibold tabular-nums text-white">
                  2.35
                </div>
              </div>
            </div>

            {/* 3-row SKU preview */}
            <div className="divide-y divide-white/[0.06] px-4">
              {PREVIEW_ROWS.map((row) => (
                <div
                  key={row.sku}
                  className="flex items-center justify-between gap-3 py-2.5 text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="truncate font-medium text-zinc-100">
                      {row.sku}
                    </span>
                    <span className="shrink-0 text-[11px] text-zinc-500">
                      {row.channel}
                    </span>
                  </div>
                  <div className="flex items-center gap-2.5 shrink-0">
                    <span className="tabular-nums text-zinc-300">{row.metric}</span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${row.tone}`}
                    >
                      {row.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Bottom 3 Capability Highlights */}
        <div className="relative z-10 grid grid-cols-3 gap-4 border-t border-white/10 pt-5 text-xs">
          <div>
            <div className="font-medium text-zinc-200">确定性财务核算</div>
            <div className="mt-0.5 text-[11.5px] text-zinc-500">
              缺项显式标注，不虚构成本
            </div>
          </div>
          <div>
            <div className="font-medium text-zinc-200">MCP 实时取数</div>
            <div className="mt-0.5 text-[11.5px] text-zinc-500">
              打通平台趋势、榜单与评价
            </div>
          </div>
          <div>
            <div className="font-medium text-zinc-200">流式 AI 助手</div>
            <div className="mt-0.5 text-[11.5px] text-zinc-500">
              随时暂停、编辑重发与溯源
            </div>
          </div>
        </div>
      </aside>
    </div>
  );
}
