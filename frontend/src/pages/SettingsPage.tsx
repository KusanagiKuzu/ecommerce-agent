import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Database,
  Pencil,
  Play,
  Plus,
  Trash2,
  XCircle,
} from "lucide-react";
import { operationsApi } from "@/api/operations";
import {
  type McpConnectionItem,
  type McpTestResult,
  settingsApi,
} from "@/api/settings";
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
import { cn, formatNumber } from "@/lib/utils";

export function SettingsPage() {
  const qc = useQueryClient();
  const [modalOpen, setModalOpen] = React.useState(false);
  const [editing, setEditing] = React.useState<McpConnectionItem | null>(null);
  const [name, setName] = React.useState("");
  const [transport, setTransport] = React.useState<"streamable_http" | "sse" | "stdio">(
    "streamable_http",
  );
  const [endpoint, setEndpoint] = React.useState("");
  const [command, setCommand] = React.useState("");
  const [argsText, setArgsText] = React.useState("");
  const [apiKey, setApiKey] = React.useState("");
  const [priority, setPriority] = React.useState("100");
  const [enabled, setEnabled] = React.useState(true);

  const [testResults, setTestResults] = React.useState<Record<number, McpTestResult>>({});
  const [testingId, setTestingId] = React.useState<number | null>(null);
  const [notice, setNotice] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const mcpQuery = useQuery({
    queryKey: ["mcp-connections"],
    queryFn: settingsApi.listMcp,
  });

  const cacheQuery = useQuery({
    queryKey: ["mcp-cache"],
    queryFn: settingsApi.getMcpCache,
  });

  const openCreate = () => {
    setEditing(null);
    setName("");
    setTransport("streamable_http");
    setEndpoint("");
    setCommand("");
    setArgsText("");
    setApiKey("");
    setPriority("100");
    setEnabled(true);
    setModalOpen(true);
  };

  const openEdit = (item: McpConnectionItem) => {
    setEditing(item);
    setName(item.name);
    setTransport(item.transport);
    setEndpoint(item.endpoint || "");
    setCommand(item.command || "");
    setArgsText((item.args ?? []).join(" "));
    setApiKey("");
    setPriority(String(item.priority || 100));
    setEnabled(item.enabled);
    setModalOpen(true);
  };

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        name: name.trim(),
        transport,
        endpoint: transport === "stdio" ? "" : endpoint.trim(),
        command: transport === "stdio" ? command.trim() : "",
        args:
          transport === "stdio" && argsText.trim()
            ? argsText.trim().split(/\s+/)
            : [],
        api_key: apiKey.trim() || undefined,
        priority: Number(priority) || 100,
        enabled,
      };
      return editing
        ? settingsApi.updateMcp(editing.id, payload)
        : settingsApi.createMcp(payload);
    },
    onSuccess: () => {
      setModalOpen(false);
      setNotice({ type: "ok", text: editing ? "MCP 连接已更新" : "MCP 连接已创建" });
      qc.invalidateQueries({ queryKey: ["mcp-connections"] });
      qc.invalidateQueries({ queryKey: ["system-status"] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "保存失败",
      }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => settingsApi.deleteMcp(id),
    onSuccess: () => {
      setNotice({ type: "ok", text: "MCP 连接已删除" });
      qc.invalidateQueries({ queryKey: ["mcp-connections"] });
      qc.invalidateQueries({ queryKey: ["system-status"] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "删除失败",
      }),
  });

  const clearCacheMutation = useMutation({
    mutationFn: settingsApi.clearMcpCache,
    onSuccess: () => {
      setNotice({ type: "ok", text: "MCP 查询缓存已清空" });
      qc.invalidateQueries({ queryKey: ["mcp-cache"] });
    },
    onError: (err) =>
      setNotice({
        type: "err",
        text: err instanceof Error ? err.message : "清理缓存失败",
      }),
  });

  const handleTest = async (id: number) => {
    setTestingId(id);
    try {
      const res = await settingsApi.testMcp(id);
      setTestResults((prev) => ({ ...prev, [id]: res }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [id]: {
          ok: false,
          detail: err instanceof Error ? err.message : "连接测试失败",
        },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const connections = mcpQuery.data ?? [];
  const enabledCount = connections.filter((c) => c.enabled).length;
  const cacheTotal = cacheQuery.data?.total ?? cacheQuery.data?.active ?? 0;

  return (
    <AppShell
      title="MCP 对接"
      status={statusQuery.data}
      headerRight={
        <>
          <Button
            variant="outline"
            disabled={clearCacheMutation.isPending}
            onClick={() => clearCacheMutation.mutate()}
          >
            <Database className="h-3.5 w-3.5" />
            清理查询缓存
          </Button>
          <Button onClick={openCreate}>
            <Plus className="h-3.5 w-3.5" />
            新增 MCP 连接
          </Button>
        </>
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

      {/* Open 4-column hairline summary strip */}
      <section className="grid grid-cols-2 gap-y-4 border-b border-border-subtle pb-6 sm:grid-cols-4 sm:divide-x sm:divide-border-subtle">
        <div className="sm:pr-6">
          <div className="text-xs text-muted-foreground">已配置连接</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(connections.length)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            支持 HTTP / SSE / stdio
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">当前启用</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(enabledCount)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            供选品与竞品监控调用
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">查询缓存</div>
          <div className="mt-1.5 text-[28px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(cacheTotal)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            降低重复外部取数消耗
          </div>
        </div>

        <div className="sm:pl-6">
          <div className="text-xs text-muted-foreground">优先数据源</div>
          <div className="mt-2 text-base font-semibold text-foreground truncate">
            {statusQuery.data?.market_source || "自动按优先级"}
          </div>
          <div className="mt-1 text-xs text-muted-foreground">
            {statusQuery.data?.auto_competitor ? "定时采集已就绪" : "按需手动触发"}
          </div>
        </div>
      </section>

      {/* Borderless MCP Connection Table */}
      <section className="mt-7">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-[14px] font-semibold text-foreground">MCP 连接列表</h2>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="border-b border-border text-[11.5px] font-medium text-muted-foreground">
                <th className="py-2.5 pr-4 text-left font-medium">连接名称</th>
                <th className="py-2.5 px-4 text-left font-medium">传输方式</th>
                <th className="py-2.5 px-4 text-left font-medium">Endpoint / 命令</th>
                <th className="py-2.5 px-4 text-right font-medium">优先级</th>
                <th className="py-2.5 px-4 text-left font-medium">状态与诊断</th>
                <th className="py-2.5 pl-4 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {connections.length === 0 ? (
                <tr>
                  <td
                    colSpan={6}
                    className="py-12 text-center text-xs text-muted-foreground"
                  >
                    {mcpQuery.isLoading
                      ? "正在加载 MCP 连接…"
                      : "暂未配置任何 MCP 连接，点击右上角「新增 MCP 连接」。"}
                  </td>
                </tr>
              ) : (
                connections.map((c) => {
                  const test = testResults[c.id];
                  return (
                    <tr key={c.id} className="hover:bg-surface-hover/50">
                      <td className="py-3 pr-4">
                        <div className="font-medium text-foreground">{c.name}</div>
                        {c.market_source && (
                          <div className="mt-0.5 text-[11px] text-success">
                            优先市场数据源
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 font-mono text-xs text-foreground-secondary">
                        {c.transport}
                      </td>
                      <td className="py-3 px-4 max-w-[300px] truncate font-mono text-xs text-muted-foreground">
                        {c.transport === "stdio"
                          ? `${c.command || ""} ${(c.args ?? []).join(" ")}`.trim()
                          : c.endpoint}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums text-foreground-secondary">
                        {c.priority}
                      </td>
                      <td className="py-3 px-4 text-xs">
                        <div className="inline-flex items-center gap-1.5">
                          <i
                            className={cn(
                              "h-1.5 w-1.5 rounded-full",
                              c.enabled ? "bg-success" : "bg-muted-foreground",
                            )}
                          />
                          <span className={c.enabled ? "text-foreground" : "text-muted-foreground"}>
                            {c.enabled ? "已启用" : "已停用"}
                          </span>
                        </div>
                        {test && (
                          <div
                            className={cn(
                              "mt-1 inline-flex items-center gap-1 text-[11px]",
                              test.ok ? "text-success" : "text-danger",
                            )}
                          >
                            {test.ok ? (
                              <>
                                <CheckCircle2 className="h-3 w-3" />
                                可用（{test.tool_count ?? test.tools?.length ?? 0} 个工具）
                              </>
                            ) : (
                              <>
                                <XCircle className="h-3 w-3" />
                                {test.diagnostic?.hint || test.detail || "连接失败"}
                              </>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="py-3 pl-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={testingId === c.id}
                            onClick={() => handleTest(c.id)}
                          >
                            <Play className="h-3 w-3" />
                            {testingId === c.id ? "测试中…" : "测试"}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => openEdit(c)}
                          >
                            <Pencil className="h-3 w-3" />
                            编辑
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="hover:text-danger"
                            onClick={() => deleteMutation.mutate(c.id)}
                          >
                            <Trash2 className="h-3 w-3" />
                            删除
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Create / Edit MCP Dialog */}
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing ? "编辑 MCP 连接" : "新增 MCP 连接"}</DialogTitle>
            <DialogDescription>
              配置外部电商数据或工具 MCP 服务，保存后可点击「测试」验证可用工具。
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              saveMutation.mutate();
            }}
            className="space-y-3.5"
          >
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  连接名称 *
                </label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="如 KlearData"
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  传输协议
                </label>
                <Select
                  value={transport}
                  onValueChange={(v) =>
                    setTransport(v as "streamable_http" | "sse" | "stdio")
                  }
                >
                  <SelectTrigger className="h-9 w-full text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="streamable_http">streamable_http</SelectItem>
                    <SelectItem value="sse">sse</SelectItem>
                    <SelectItem value="stdio">stdio（仅管理员）</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            {transport === "stdio" ? (
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-foreground-secondary">
                    执行命令 *
                  </label>
                  <input
                    required
                    value={command}
                    onChange={(e) => setCommand(e.target.value)}
                    placeholder="npx / uvx / python"
                    className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-foreground-secondary">
                    参数（空格分隔）
                  </label>
                  <input
                    value={argsText}
                    onChange={(e) => setArgsText(e.target.value)}
                    placeholder="-y @example/mcp"
                    className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  Endpoint URL *
                </label>
                <input
                  type="url"
                  required
                  value={endpoint}
                  onChange={(e) => setEndpoint(e.target.value)}
                  placeholder="https://api.example.com/mcp"
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  API Key（留空保持不变）
                </label>
                <input
                  type="password"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder="可选"
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-foreground-secondary">
                  优先级（数字越小越优先）
                </label>
                <input
                  type="number"
                  min={1}
                  value={priority}
                  onChange={(e) => setPriority(e.target.value)}
                  className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm tabular-nums outline-none focus:border-foreground"
                />
              </div>
            </div>

            <label className="flex items-center gap-2 text-xs text-foreground-secondary cursor-pointer">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="rounded border-border"
              />
              启用此连接
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setModalOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? "保存中…" : "保存连接"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
