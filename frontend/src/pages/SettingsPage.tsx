import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Database,
  Pencil,
  Play,
  Plus,
  Search,
  Terminal,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import { operationsApi } from "@/api/operations";
import {
  type McpConnectionItem,
  type McpTestResult,
  type McpToolInfo,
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

import { PermissionSettings } from "@/components/chat/ToolPermissions";

export function SettingsPage() {
  const [reviewConnection, setReviewConnection] = React.useState(0);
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
  const [activeToolsConn, setActiveToolsConn] = React.useState<McpConnectionItem | null>(
    null,
  );
  const [toolFilter, setToolFilter] = React.useState("");
  const [selectedTool, setSelectedTool] = React.useState<McpToolInfo | null>(null);
  const [toolArgsText, setToolArgsText] = React.useState("{}");
  const [toolCallBusy, setToolCallBusy] = React.useState(false);
  const [toolCallOutput, setToolCallOutput] = React.useState<string | null>(null);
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
    onSuccess: (connection) => {
      if (connection.enabled) setReviewConnection(connection.id);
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

  const normalizeTools = (raw: McpTestResult["tools"]): McpToolInfo[] =>
    (raw ?? []).map((item) =>
      typeof item === "string"
        ? { name: item }
        : {
            name: item.name,
            description: item.description,
            inputSchema: item.inputSchema,
          },
    );

  const handleTest = async (conn: McpConnectionItem, openToolsPanel = false) => {
    setTestingId(conn.id);
    if (openToolsPanel) {
      setActiveToolsConn(conn);
      setSelectedTool(null);
      setToolCallOutput(null);
      setToolFilter("");
    }
    try {
      const res = await settingsApi.testMcp(conn.id);
      setTestResults((prev) => ({ ...prev, [conn.id]: res }));
      if (res.ok) {
        setActiveToolsConn(conn);
      }
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [conn.id]: {
          ok: false,
          detail: err instanceof Error ? err.message : "连接测试失败",
        },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const handleCallTool = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeToolsConn || !selectedTool) return;
    setToolCallBusy(true);
    setToolCallOutput(null);
    try {
      const parsedArgs = toolArgsText.trim() ? JSON.parse(toolArgsText) : {};
      const res = await settingsApi.callMcpTool(
        activeToolsConn.id,
        selectedTool.name,
        parsedArgs,
      );
      setToolCallOutput(JSON.stringify(res, null, 2));
    } catch (err) {
      setToolCallOutput(
        `调用失败：${err instanceof Error ? err.message : "参数或执行错误"}`,
      );
    } finally {
      setToolCallBusy(false);
    }
  };

  const activeToolsList = React.useMemo(() => {
    if (!activeToolsConn) return [];
    const list = normalizeTools(testResults[activeToolsConn.id]?.tools);
    const q = toolFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        (t.description || "").toLowerCase().includes(q),
    );
  }, [activeToolsConn, testResults, toolFilter]);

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
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(connections.length)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            支持 HTTP / SSE / stdio
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">当前启用</div>
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(enabledCount)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            供选品与竞品监控调用
          </div>
        </div>

        <div className="sm:px-6">
          <div className="text-xs text-muted-foreground">查询缓存</div>
          <div className="mt-1.5 text-[32px] font-semibold tracking-tight tabular-nums leading-none text-foreground">
            {formatNumber(cacheTotal)}
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            降低重复外部取数消耗
          </div>
        </div>

        <div className="sm:pl-6">
          <div className="text-xs text-muted-foreground">多源调度策略</div>
          <div className="mt-2 text-base font-semibold text-foreground truncate">
            按优先级自动切换
          </div>
          <div className="mt-1 text-xs text-muted-foreground">
            额度不足或限流时自动顺延备用源
          </div>
        </div>
      </section>

      {/* Borderless MCP Connection Table */}
      <section className="mt-7">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-semibold text-foreground">MCP 连接列表</h2>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-medium text-muted-foreground">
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
                          <div className="mt-0.5 text-xs text-success">
                            优先市场数据源
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 font-mono text-xs text-foreground-secondary">
                        {c.transport}
                      </td>
                      <td className="py-3 px-4 max-w-[360px] truncate font-mono text-xs text-muted-foreground">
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
                              "mt-1 inline-flex items-center gap-1 text-xs",
                              test.ok ? "text-success" : "text-danger",
                            )}
                          >
                            {test.ok ? (
                              <button
                                type="button"
                                onClick={() => setActiveToolsConn(c)}
                                className="inline-flex items-center gap-1 underline-offset-2 hover:underline cursor-pointer"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                可用（{test.tool_count ?? test.tools?.length ?? 0} 个工具，点击查看）
                              </button>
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
                            onClick={() => handleTest(c, true)}
                          >
                            <Wrench className="h-3 w-3" />
                            {testingId === c.id ? "读取中…" : "工具列表"}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={testingId === c.id}
                            onClick={() => handleTest(c, false)}
                          >
                            <Play className="h-3 w-3" />
                            测试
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

      {/* Discovered MCP Tools Explorer & Live Tool Debugger Dialog */}
      <Dialog
        open={Boolean(activeToolsConn)}
        onOpenChange={(open) => {
          if (!open) {
            setActiveToolsConn(null);
            setSelectedTool(null);
            setToolCallOutput(null);
          }
        }}
      >
        <DialogContent className="max-w-4xl max-h-[85vh] flex flex-col">
          <DialogHeader>
            <DialogTitle>
              {activeToolsConn?.name} · 可用工具列表（
              {activeToolsConn
                ? normalizeTools(testResults[activeToolsConn.id]?.tools).length
                : 0}
              ）
            </DialogTitle>
            <DialogDescription>
              点击左侧任意工具查看说明并输入 JSON 参数进行在线调用调试。
            </DialogDescription>
          </DialogHeader>

          {activeToolsConn && (
            <div className="flex min-h-0 flex-1 flex-col space-y-4">
              <div className="flex items-center justify-between gap-3">
                <div className="relative w-64">
                  <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
                  <input
                    type="search"
                    value={toolFilter}
                    onChange={(e) => setToolFilter(e.target.value)}
                    placeholder="筛选工具名称或说明…"
                    className="h-8 w-full rounded-lg border border-border-subtle bg-surface-subtle/50 pl-8 pr-2.5 text-xs outline-none focus:border-border-strong focus:bg-surface"
                  />
                </div>
                <span className="text-xs text-muted-foreground">
                  共匹配 {activeToolsList.length} 个工具
                </span>
              </div>

              {testingId === activeToolsConn.id ? (
                <div className="py-12 text-center text-xs text-muted-foreground">
                  正在连接 {activeToolsConn.name} 并拉取工具清单…
                </div>
              ) : testResults[activeToolsConn.id] && !testResults[activeToolsConn.id].ok ? (
                <div className="rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-xs text-danger">
                  {testResults[activeToolsConn.id].diagnostic?.hint ||
                    testResults[activeToolsConn.id].detail ||
                    "无法获取工具列表"}
                </div>
              ) : (
                <div className="grid min-h-0 flex-1 grid-cols-1 gap-5 overflow-hidden lg:grid-cols-[minmax(0,1fr)_440px]">
                  <div className="max-h-[55vh] divide-y divide-border-subtle overflow-y-auto rounded-lg border border-border-subtle">
                    {activeToolsList.length === 0 ? (
                      <div className="py-10 text-center text-xs text-muted-foreground">
                        暂无匹配的工具。
                      </div>
                    ) : (
                      activeToolsList.map((tool) => (
                        <button
                          key={tool.name}
                          type="button"
                          onClick={() => {
                            setSelectedTool(tool);
                            setToolArgsText("{}");
                            setToolCallOutput(null);
                          }}
                          className={cn(
                            "flex w-full flex-col items-start gap-1 px-3.5 py-3 text-left transition-colors cursor-pointer",
                            selectedTool?.name === tool.name
                              ? "bg-surface-subtle"
                              : "hover:bg-surface-hover/50",
                          )}
                        >
                          <span className="font-mono text-xs font-semibold text-foreground">
                            {tool.name}
                          </span>
                          {tool.description && (
                            <span className="line-clamp-2 text-xs text-muted-foreground">
                              {tool.description}
                            </span>
                          )}
                        </button>
                      ))
                    )}
                  </div>

                  <div className="max-h-[55vh] overflow-y-auto border-t border-border-subtle pt-4 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
                    {!selectedTool ? (
                      <div className="flex h-full min-h-[200px] flex-col items-center justify-center text-center text-xs text-muted-foreground">
                        <Terminal className="mb-2 h-5 w-5 opacity-50" />
                        在左侧选择一个工具查看入参并在线调用调试
                      </div>
                    ) : (
                      <form onSubmit={handleCallTool} className="space-y-3">
                        <div>
                          <div className="font-mono text-xs font-semibold text-foreground">
                            {selectedTool.name}
                          </div>
                          {selectedTool.description && (
                            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                              {selectedTool.description}
                            </p>
                          )}
                        </div>
                        <div className="space-y-1">
                          <label className="text-xs font-medium text-foreground-secondary">
                            调用参数（JSON）
                          </label>
                          <textarea
                            rows={4}
                            value={toolArgsText}
                            onChange={(e) => setToolArgsText(e.target.value)}
                            className="w-full rounded-lg border border-border bg-surface p-2.5 font-mono text-xs outline-none focus:border-foreground"
                          />
                        </div>
                        <Button
                          type="submit"
                          size="sm"
                          disabled={toolCallBusy || !activeToolsConn.enabled}
                        >
                          <Play className="h-3 w-3" />
                          {toolCallBusy ? "调用中…" : "执行工具调用"}
                        </Button>
                        {toolCallOutput && (
                          <pre className="max-h-56 overflow-auto rounded-lg border border-border-subtle bg-surface-subtle p-3 font-mono text-xs leading-relaxed text-foreground">
                            {toolCallOutput}
                          </pre>
                        )}
                      </form>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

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
                  placeholder="如 市场数据源 / 1688货源"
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
      {reviewConnection > 0 && <PermissionSettings initialConnection={reviewConnection} close={() => setReviewConnection(0)} />}
    </AppShell>
  );
}
