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
  PanelLeftClose,
  PanelLeftOpen,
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
}

const NAV_GROUPS: { title?: string; items: NavItem[] }[] = [
  {
    items: [
      { label: "运营总览", to: "/", icon: BarChart3 },
      { label: "市场商品动态", to: "/competitors", icon: Activity },
    ],
  },
  {
    title: "AI 工作台",
    items: [
      { label: "市场趋势与推广", to: "/market", icon: TrendingUp },
      { label: "商品开发洞察", to: "/consumer", icon: Sparkles },
      { label: "商品文案", to: "/copy", icon: FileText },
      { label: "AI 助手", to: "/assistant", icon: Bot },
      { label: "业务知识库", to: "/rag", icon: BookOpen },
    ],
  },
  {
    title: "系统",
    items: [{ label: "MCP 对接", to: "/settings", icon: Plug }],
  },
];

interface AppShellProps {
  title: string;
  headerRight?: React.ReactNode;
  status?: SystemStatus;
  fullBleed?: boolean;
  children: React.ReactNode;
}

export function AppShell({
  title,
  headerRight,
  status,
  fullBleed = false,
  children,
}: AppShellProps) {
  const navigate = useNavigate();
  const user = status?.user || getStoredUser();
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(() => {
    try {
      return localStorage.getItem("app_sidebar_collapsed") === "1";
    } catch {
      return false;
    }
  });
  const toggleSidebarCollapsed = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("app_sidebar_collapsed", next ? "1" : "0");
      } catch {
        // ignore
      }
      return next;
    });
  };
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
      ? "PostgreSQL"
      : status?.database || "连接中";

  const avatarChar = (user?.display_name || user?.username || "U").slice(0, 1);

  return (
    <div className="min-h-screen bg-canvas text-foreground flex">
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Mercury/Claude-style whisper-light collapsible monochrome sidebar */}
      <aside
        className={cn(
          "no-print fixed inset-y-0 left-0 z-40 flex shrink-0 flex-col border-r border-border-subtle bg-sidebar transition-all duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          sidebarCollapsed ? "lg:w-[58px]" : "w-[220px]",
          mobileOpen ? "translate-x-0 w-[220px]" : "-translate-x-full",
        )}
      >
        <div className={cn("flex h-14 items-center px-3", sidebarCollapsed ? "justify-center" : "justify-between px-4")}>
          <NavLink
            to="/"
            className="flex items-center gap-2.5 text-[14px] font-semibold tracking-tight text-foreground"
            title="电商运营台"
          >
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-primary text-[11px] font-bold text-primary-foreground">
              E
            </span>
            {!sidebarCollapsed && <span>电商运营台</span>}
          </NavLink>
          {!sidebarCollapsed && (
            <button
              type="button"
              onClick={toggleSidebarCollapsed}
              className="hidden rounded-md p-1 text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground lg:inline-flex cursor-pointer"
              title="收起主导航栏"
            >
              <PanelLeftClose className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            className="rounded-md p-1 text-muted-foreground hover:bg-surface-hover lg:hidden"
            onClick={() => setMobileOpen(false)}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-2 py-2">
          {NAV_GROUPS.map((group, gi) => (
            <div key={gi}>
              {group.title && !sidebarCollapsed && (
                <div className="mb-1 px-2.5 text-[11px] font-medium text-muted-foreground/80">
                  {group.title}
                </div>
              )}
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.to === "/"}
                      title={item.label}
                      onClick={() => setMobileOpen(false)}
                      className={({ isActive }) =>
                        cn(
                          "group flex items-center rounded-lg py-1.5 text-[13px] transition-colors",
                          sidebarCollapsed ? "justify-center px-0" : "gap-2.5 px-2.5",
                          isActive
                            ? "bg-border/60 font-medium text-foreground"
                            : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <Icon
                            className={cn(
                              "h-[15px] w-[15px] shrink-0 stroke-[1.75]",
                              isActive
                                ? "text-foreground"
                                : "text-muted-foreground/80 group-hover:text-foreground",
                            )}
                          />
                          {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                        </>
                      )}
                    </NavLink>
                  );
                })}
                {group.title === "系统" && user?.role === "admin" && (
                  <NavLink
                    to="/users"
                    title="用户管理"
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      cn(
                        "group flex items-center rounded-lg py-1.5 text-[13px] transition-colors",
                        sidebarCollapsed ? "justify-center px-0" : "gap-2.5 px-2.5",
                        isActive
                          ? "bg-border/60 font-medium text-foreground"
                          : "text-muted-foreground hover:bg-surface-hover hover:text-foreground",
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Users
                          className={cn(
                            "h-[15px] w-[15px] shrink-0 stroke-[1.75]",
                            isActive
                              ? "text-foreground"
                              : "text-muted-foreground/80 group-hover:text-foreground",
                          )}
                        />
                        {!sidebarCollapsed && <span className="truncate">用户管理</span>}
                      </>
                    )}
                  </NavLink>
                )}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-border-subtle px-2.5 py-3 space-y-2">
          {sidebarCollapsed ? (
            <div className="flex flex-col items-center gap-2">
              <button
                type="button"
                onClick={toggleSidebarCollapsed}
                className="rounded-md p-1.5 text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                title="展开主导航栏"
              >
                <PanelLeftOpen className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={toggleTheme}
                className="rounded-md p-1.5 text-muted-foreground hover:bg-surface-hover hover:text-foreground cursor-pointer"
                title={dark ? "切换到浅色模式" : "切换到深色模式"}
              >
                {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              </button>
            </div>
          ) : (
            <div className="flex items-center justify-between px-1.5">
              <span className="inline-flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
                <span
                  className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    status ? "bg-success" : "bg-muted-foreground",
                  )}
                />
                {dbLabel}
              </span>
              <button
                type="button"
                onClick={toggleTheme}
                className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground cursor-pointer"
                title={dark ? "切换到浅色模式" : "切换到深色模式"}
                aria-label="切换主题"
              >
                {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              </button>
            </div>
          )}

          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <button
                type="button"
                className={cn(
                  "flex w-full items-center rounded-lg py-1.5 text-left transition-colors hover:bg-surface-hover cursor-pointer",
                  sidebarCollapsed ? "justify-center px-0" : "gap-2 px-1.5",
                )}
              >
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-border text-[11px] font-semibold text-foreground">
                  {avatarChar}
                </span>
                {!sidebarCollapsed && (
                  <>
                    <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-foreground-secondary">
                      {user?.display_name || "系统管理员"}
                    </span>
                    <ChevronDown className="h-3 w-3 text-muted-foreground" />
                  </>
                )}
              </button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                side="top"
                align="start"
                sideOffset={6}
                className="z-50 w-48 rounded-lg border border-border bg-surface p-1 shadow-lg"
              >
                <DropdownMenu.Item
                  onSelect={() => {
                    setPwdMsg(null);
                    setPwdOpen(true);
                  }}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-foreground-secondary outline-none hover:bg-surface-hover hover:text-foreground"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  修改密码
                </DropdownMenu.Item>
                <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />
                <DropdownMenu.Item
                  onSelect={handleLogout}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] text-danger outline-none hover:bg-danger-soft"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  退出登录
                </DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        </div>
      </aside>

      {/* Pure open white main canvas */}
      <div className="flex min-w-0 flex-1 flex-col bg-canvas">
        <header className="no-print sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-border-subtle bg-canvas/90 px-7 backdrop-blur-md">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-md p-1.5 text-muted-foreground hover:bg-surface-hover lg:hidden"
              aria-label="打开菜单"
            >
              <Menu className="h-4 w-4" />
            </button>
            <h1 className="truncate text-[16px] font-semibold tracking-tight text-foreground">
              {title}
            </h1>
          </div>
          {headerRight && (
            <div className="flex shrink-0 items-center gap-2">{headerRight}</div>
          )}
        </header>

        <main
          className={cn(
            "w-full flex-1",
            fullBleed ? "min-h-0 p-0" : "mx-auto max-w-[1360px] px-7 py-6",
          )}
        >
          {children}
        </main>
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
                className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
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
                className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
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
