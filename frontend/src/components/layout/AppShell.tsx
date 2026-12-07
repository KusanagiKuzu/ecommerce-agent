import * as React from "react";
import { NavLink, useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  ChevronDown,
  FileText,
  KeyRound,
  LogOut,
  Menu,
  Moon,
  Plug,
  Sparkles,
  Sun,
  TrendingUp,
  Users,
  X,
} from "lucide-react";
import { apiFetch, clearAuth, getStoredUser } from "@/api/client";
import type { SystemStatus } from "@/api/operations";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: string;
}

const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: "核心功能",
    items: [
      { label: "运营总览", to: "/", icon: BarChart3 },
      { label: "市场商品动态", to: "/competitors", icon: Activity, badge: "P3" },
    ],
  },
  {
    title: "AI 工具",
    items: [
      { label: "市场趋势与推广", to: "/market", icon: TrendingUp, badge: "P4" },
      { label: "商品开发洞察", to: "/consumer", icon: Sparkles, badge: "P4" },
      { label: "商品文案", to: "/copy", icon: FileText, badge: "P4" },
      { label: "AI 助手", to: "/assistant", icon: Bot, badge: "P4" },
      { label: "业务知识库", to: "/rag-bridge", icon: BookOpen, badge: "P4" },
    ],
  },
  {
    title: "设置",
    items: [{ label: "MCP 对接", to: "/settings", icon: Plug, badge: "P5" }],
  },
];

interface AppShellProps {
  title: string;
  subtitle?: string;
  headerRight?: React.ReactNode;
  status?: SystemStatus;
  children: React.ReactNode;
}

export function AppShell({
  title,
  subtitle,
  headerRight,
  status,
  children,
}: AppShellProps) {
  const navigate = useNavigate();
  const user = status?.user || getStoredUser();
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const [dark, setDark] = React.useState(() =>
    document.documentElement.classList.contains("dark"),
  );
  const [pwdOpen, setPwdOpen] = React.useState(false);
  const [oldPassword, setOldPassword] = React.useState("");
  const [newPassword, setNewPassword] = React.useState("");
  const [pwdMsg, setPwdMsg] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );
  const [pwdBusy, setPwdBusy] = React.useState(false);

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    document.documentElement.dataset.theme = next ? "dark" : "light";
    try {
      localStorage.setItem("app_theme", next ? "dark" : "light");
    } catch {
      // ignore
    }
  };

  const handleLogout = () => {
    clearAuth();
    navigate("/login", { replace: true });
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwdBusy(true);
    setPwdMsg(null);
    try {
      await apiFetch("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          old_password: oldPassword,
          new_password: newPassword,
        }),
      });
      setPwdMsg({ type: "ok", text: "密码修改成功" });
      setOldPassword("");
      setNewPassword("");
    } catch (err) {
      setPwdMsg({
        type: "err",
        text: err instanceof Error ? err.message : "密码修改失败",
      });
    } finally {
      setPwdBusy(false);
    }
  };

  const dbLabel =
    status?.database === "postgresql"
      ? "PostgreSQL 已连接"
      : status?.database
        ? `${status.database} 已连接`
        : "连接中…";

  const avatarChar = (user?.display_name || user?.username || "U").slice(0, 1);

  return (
    <div className="min-h-screen bg-canvas text-foreground flex">
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/40 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <aside
        className={cn(
          "no-print fixed inset-y-0 left-0 z-40 flex w-[232px] shrink-0 flex-col border-r border-border bg-surface transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-border-subtle px-4">
          <NavLink
            to="/"
            className="flex items-center gap-2.5 text-[15px] font-semibold tracking-tight text-foreground"
          >
            <img
              src="/static/brand.svg"
              alt=""
              className="h-7 w-7 rounded-lg"
            />
            <span>电商运营台</span>
          </NavLink>
          <button
            type="button"
            className="rounded-md p-1 text-muted-foreground hover:bg-surface-hover lg:hidden"
            onClick={() => setMobileOpen(false)}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
          {NAV_GROUPS.map((group) => (
            <div key={group.title}>
              <div className="mb-1.5 px-2.5 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
                {group.title}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.to === "/"}
                      onClick={() => setMobileOpen(false)}
                      className={({ isActive }) =>
                        cn(
                          "group relative flex items-center justify-between rounded-lg px-2.5 py-2 text-[13.5px] font-medium transition-colors",
                          isActive
                            ? "bg-primary-soft text-primary font-semibold"
                            : "text-foreground-secondary hover:bg-surface-hover hover:text-foreground",
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          {isActive && (
                            <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r-full bg-primary" />
                          )}
                          <span className="flex items-center gap-2.5 min-w-0">
                            <Icon
                              className={cn(
                                "h-4 w-4 shrink-0",
                                isActive
                                  ? "text-primary"
                                  : "text-muted-foreground group-hover:text-foreground",
                              )}
                            />
                            <span className="truncate">{item.label}</span>
                          </span>
                          {item.badge && (
                            <span className="rounded bg-surface-subtle px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                              {item.badge}
                            </span>
                          )}
                        </>
                      )}
                    </NavLink>
                  );
                })}
                {group.title === "设置" && user?.role === "admin" && (
                  <a
                    href="/legacy#settings"
                    className="group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13.5px] font-medium text-foreground-secondary transition-colors hover:bg-surface-hover hover:text-foreground"
                  >
                    <Users className="h-4 w-4 shrink-0 text-muted-foreground group-hover:text-foreground" />
                    <span className="truncate">用户管理</span>
                  </a>
                )}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-border p-3 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="inline-flex min-w-0 items-center gap-1.5 rounded-full border border-border-subtle bg-surface-subtle px-2.5 py-1 text-[11.5px] text-muted-foreground">
              <span
                className={cn(
                  "h-1.5 w-1.5 shrink-0 rounded-full",
                  status ? "bg-success" : "bg-muted-foreground",
                )}
              />
              <span className="truncate">{dbLabel}</span>
            </div>
            <button
              type="button"
              onClick={toggleTheme}
              className="inline-flex h-7 items-center gap-1 rounded-full border border-border bg-surface px-2.5 text-[11.5px] font-medium text-foreground-secondary transition-colors hover:bg-surface-hover hover:text-foreground cursor-pointer"
              title="切换深色/浅色主题"
            >
              {dark ? (
                <>
                  <Moon className="h-3 w-3 text-primary" />
                  <span>深色</span>
                </>
              ) : (
                <>
                  <Sun className="h-3 w-3 text-warning" />
                  <span>浅色</span>
                </>
              )}
            </button>
          </div>

          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <button
                type="button"
                className="flex w-full items-center gap-2.5 rounded-lg border border-border-subtle bg-surface-subtle/70 px-2.5 py-2 text-left transition-colors hover:bg-surface-hover cursor-pointer"
              >
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary text-xs font-semibold text-white">
                  {avatarChar}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-semibold leading-tight text-foreground">
                    {user?.display_name || "已登录用户"}
                  </span>
                  <span className="block truncate text-[11px] text-muted-foreground">
                    {user?.role === "admin" ? "系统管理员" : "运营成员"}
                  </span>
                </span>
                <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
              </button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                side="top"
                align="start"
                sideOffset={6}
                className="z-50 w-52 rounded-lg border border-border bg-surface p-1 shadow-lg"
              >
                <DropdownMenu.Item
                  onSelect={() => {
                    setPwdMsg(null);
                    setPwdOpen(true);
                  }}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-2 text-[13px] text-foreground-secondary outline-none hover:bg-surface-hover hover:text-foreground"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  修改密码
                </DropdownMenu.Item>
                <DropdownMenu.Separator className="my-1 h-px bg-border" />
                <DropdownMenu.Item
                  onSelect={handleLogout}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-2 text-[13px] text-danger outline-none hover:bg-danger-soft"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  退出登录
                </DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-border bg-surface/90 px-5 backdrop-blur-md">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-border p-1.5 text-foreground-secondary hover:bg-surface-hover lg:hidden"
              aria-label="打开菜单"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex min-w-0 items-baseline gap-2.5">
              <h1 className="truncate text-[18px] font-semibold tracking-tight text-foreground">
                {title}
              </h1>
              {subtitle && (
                <span className="hidden text-xs text-muted-foreground sm:inline">
                  {subtitle}
                </span>
              )}
            </div>
          </div>
          {headerRight && (
            <div className="flex shrink-0 items-center gap-2.5">{headerRight}</div>
          )}
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-5">{children}</main>
      </div>

      <Dialog open={pwdOpen} onOpenChange={setPwdOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>修改登录密码</DialogTitle>
            <DialogDescription>修改当前账号的登录密码，立即生效。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleChangePassword} className="space-y-3.5">
            <div className="space-y-1">
              <label className="text-xs font-medium text-foreground-secondary">
                当前密码
              </label>
              <input
                type="password"
                required
                value={oldPassword}
                onChange={(e) => setOldPassword(e.target.value)}
                className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-foreground-secondary">
                新密码
              </label>
              <input
                type="password"
                required
                minLength={6}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20"
              />
            </div>
            {pwdMsg && (
              <p
                className={cn(
                  "text-xs",
                  pwdMsg.type === "ok" ? "text-success" : "text-danger",
                )}
              >
                {pwdMsg.text}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setPwdOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={pwdBusy}>
                {pwdBusy ? "提交中…" : "确认修改"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
