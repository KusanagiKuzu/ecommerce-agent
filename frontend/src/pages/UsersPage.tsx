import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Shield, UserCheck, UserX } from "lucide-react";
import { operationsApi } from "@/api/operations";
import { type AdminUserItem, settingsApi } from "@/api/settings";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

export function UsersPage() {
  const qc = useQueryClient();
  const [modalOpen, setModalOpen] = React.useState(false);
  const [editing, setEditing] = React.useState<AdminUserItem | null>(null);
  const [username, setUsername] = React.useState("");
  const [displayName, setDisplayName] = React.useState("");
  const [role, setRole] = React.useState<"admin" | "user">("user");
  const [password, setPassword] = React.useState("");
  const [notice, setNotice] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: settingsApi.listUsers,
  });

  const openCreate = () => {
    setEditing(null);
    setUsername("");
    setDisplayName("");
    setRole("user");
    setPassword("");
    setModalOpen(true);
  };

  const openEdit = (u: AdminUserItem) => {
    setEditing(u);
    setUsername(u.username);
    setDisplayName(u.display_name);
    setRole(u.role);
    setPassword("");
    setModalOpen(true);
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      editing
        ? settingsApi.updateUser(editing.username, {
            display_name: displayName.trim(),
            role,
            password: password.trim() || undefined,
          })
        : settingsApi.createUser({
            username: username.trim(),
            display_name: displayName.trim() || username.trim(),
            role,
            password,
          }),
    onSuccess: () => {
      setModalOpen(false);
      setNotice({ type: "ok", text: editing ? "用户信息已更新" : "新用户已创建" });
      qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "操作失败",
      }),
  });

  const toggleMutation = useMutation({
    mutationFn: ({ uname, active }: { uname: string; active: boolean }) =>
      settingsApi.updateUser(uname, { is_active: active }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-users"] }),
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "状态更新失败",
      }),
  });

  const users = usersQuery.data ?? [];
  const currentUsername = statusQuery.data?.user?.username;

  return (
    <AppShell
      title="用户管理"
      status={statusQuery.data}
      headerRight={
        <Button onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" />
          创建用户
        </Button>
      }
    >
      {notice && (
        <div
          className={cn(
            "mb-5 flex items-center justify-between rounded-lg border px-3.5 py-2 text-xs",
            notice.type === "ok"
              ? "border-success-border bg-success-soft text-success"
              : "border-danger-border bg-danger-soft text-danger",
          )}
        >
          <span>{notice.text}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="opacity-70 hover:opacity-100 cursor-pointer"
          >
            关闭
          </button>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr className="border-b border-border text-[11.5px] font-medium text-muted-foreground">
              <th className="py-2.5 pr-4 text-left font-medium">成员</th>
              <th className="py-2.5 px-4 text-left font-medium">角色</th>
              <th className="py-2.5 px-4 text-left font-medium">状态</th>
              <th className="py-2.5 px-4 text-left font-medium">最近登录</th>
              <th className="py-2.5 pl-4 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-subtle">
            {users.length === 0 ? (
              <tr>
                <td
                  colSpan={5}
                  className="py-12 text-center text-xs text-muted-foreground"
                >
                  {usersQuery.isLoading
                    ? "正在加载成员列表…"
                    : "暂无成员数据或当前账号无管理员权限。"}
                </td>
              </tr>
            ) : (
              users.map((u) => {
                const isSelf = u.username === currentUsername;
                return (
                  <tr key={u.username} className="hover:bg-surface-hover/50">
                    <td className="py-3 pr-4">
                      <div className="font-medium text-foreground">
                        {u.display_name}
                        {isSelf && (
                          <span className="ml-2 text-[11px] font-normal text-muted-foreground">
                            (当前账号)
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                        @{u.username}
                      </div>
                    </td>
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1.5 text-xs text-foreground-secondary">
                        {u.role === "admin" && (
                          <Shield className="h-3.5 w-3.5 text-foreground" />
                        )}
                        {u.role === "admin" ? "系统管理员" : "运营成员"}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1.5 text-xs">
                        <i
                          className={cn(
                            "h-1.5 w-1.5 rounded-full",
                            u.is_active ? "bg-success" : "bg-muted-foreground",
                          )}
                        />
                        <span
                          className={
                            u.is_active ? "text-foreground" : "text-muted-foreground"
                          }
                        >
                          {u.is_active ? "正常" : "已禁用"}
                        </span>
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs tabular-nums text-muted-foreground">
                      {u.last_login
                        ? new Date(u.last_login).toLocaleString("zh-CN")
                        : "从未登录"}
                    </td>
                    <td className="py-3 pl-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => openEdit(u)}
                        >
                          <Pencil className="h-3 w-3" />
                          编辑
                        </Button>
                        {!isSelf && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() =>
                              toggleMutation.mutate({
                                uname: u.username,
                                active: !u.is_active,
                              })
                            }
                          >
                            {u.is_active ? (
                              <>
                                <UserX className="h-3 w-3" />
                                禁用
                              </>
                            ) : (
                              <>
                                <UserCheck className="h-3 w-3" />
                                启用
                              </>
                            )}
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editing ? `编辑用户：${editing.username}` : "创建新用户"}</DialogTitle>
            <DialogDescription>
              {editing ? "可更新显示名称、角色或重置密码。" : "为团队成员分配运营台登录账号。"}
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              saveMutation.mutate();
            }}
            className="space-y-3.5"
          >
            {!editing && (
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  用户名 *
                </label>
                <input
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="英文或数字账号"
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
            )}
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  显示名称
                </label>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="如 运营小王"
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  角色
                </label>
                <Select
                  value={role}
                  onValueChange={(v) => setRole(v as "admin" | "user")}
                >
                  <SelectTrigger className="h-9 w-full text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="user">运营成员</SelectItem>
                    <SelectItem value="admin">系统管理员</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-foreground-secondary">
                {editing ? "重置密码（留空则不修改）" : "初始密码 *"}
              </label>
              <input
                type="password"
                required={!editing}
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="至少 6 位"
                className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setModalOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? "保存中…" : "确认保存"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
