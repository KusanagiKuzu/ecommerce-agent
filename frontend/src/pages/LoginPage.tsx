import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRight, Eye, EyeOff, Lock, Moon, Sun, User } from "lucide-react";
import { apiFetch, saveAuth } from "@/api/client";
import loginHeroImg from "@/assets/login-hero.jpg";
import { Button } from "@/components/ui/button";

export function LoginPage() {
  const client = useQueryClient();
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
      client.clear();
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
    <div className="grid min-h-screen bg-canvas text-foreground lg:h-screen lg:grid-cols-2 lg:overflow-hidden">
      {/* Left Pane: Borderless Open-Canvas Sign-In */}
      <div className="flex flex-col justify-between px-6 py-6 sm:px-10 sm:py-8">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-foreground text-xs font-bold text-canvas">
              E
            </span>
            <span className="text-base font-semibold tracking-tight text-foreground">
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

        <main className="mx-auto my-auto w-full max-w-[350px] py-12">
          <div className="mb-8">
            <h1 className="text-[26px] font-semibold tracking-tight text-foreground">
              欢迎回来
            </h1>
            <p className="mt-1.5 text-sm text-muted-foreground">
              登录您的账号以进入电商运营工作台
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
              {busy ? "正在验证…" : "登录"}
              {!busy && <ArrowRight className="h-4 w-4" />}
            </Button>
          </form>
        </main>

        <footer className="flex items-center justify-between text-xs text-muted-foreground">
          <span>电商 Agent 运营台</span>
          <span className="font-mono">v2.0</span>
        </footer>
      </div>

      {/* Right Pane: Swiss Editorial Poster Composition (Top-left lockup + Glass artwork + Bottom hairline anchor) */}
      <aside className="hidden h-full min-h-0 p-3 lg:block">
        <div className="relative h-full w-full overflow-hidden rounded-2xl bg-[#0B0C0E]">
          <img
            src={loginHeroImg}
            alt=""
            className="h-full w-full object-cover object-center select-none"
          />
          {/* Subtle top-left & bottom vignettes for effortless legibility */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-b from-[#090B0E]/70 via-transparent to-[#090B0E]/80"
          />

          {/* Top-Left Editorial Lockup (sits cleanly in the unobstructed dark upper-left space) */}
          <div className="pointer-events-none absolute left-10 top-10 max-w-[340px] select-none xl:left-12 xl:top-12">
            <div className="flex items-center gap-2">
              <svg
                viewBox="0 0 24 24"
                fill="currentColor"
                aria-hidden="true"
                className="h-3.5 w-3.5 text-emerald-300/90"
              >
                <path d="M12 2L13.9 9.1L21 11L13.9 12.9L12 20L10.1 12.9L3 11L10.1 9.1L12 2Z" />
              </svg>
              <span className="text-xs font-medium tracking-[0.28em] uppercase text-zinc-300/85">
                Commerce Intelligence
              </span>
            </div>
            <h2 className="mt-3 flex items-baseline gap-2.5 pb-1 text-[40px] leading-tight tracking-[-0.03em] xl:text-[46px]">
              <span className="bg-gradient-to-b from-white via-zinc-100 to-zinc-300 bg-clip-text font-semibold text-transparent">
                AURA
              </span>
              <span className="bg-gradient-to-r from-emerald-200 via-teal-200 to-emerald-400 bg-clip-text font-light text-transparent">
                Agent
              </span>
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-zinc-300/75">
              以确定性财务核算与实时市场证据，驱动每日电商经营决策。
            </p>
          </div>

          {/* Bottom Minimal Hairline Anchor */}
          <div className="pointer-events-none absolute inset-x-10 bottom-8 flex items-center justify-between border-t border-white/15 pt-4 text-[12.5px] font-medium tracking-[0.18em] uppercase text-zinc-300/75 select-none xl:inset-x-12 xl:bottom-9">
            <span>Margin &amp; ROI</span>
            <span className="h-1 w-1 rounded-full bg-white/30" />
            <span>MCP Live Data</span>
            <span className="h-1 w-1 rounded-full bg-white/30" />
            <span>Multi-Agent</span>
          </div>
        </div>
      </aside>
    </div>
  );
}
