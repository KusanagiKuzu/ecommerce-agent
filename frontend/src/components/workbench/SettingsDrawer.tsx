import type { TourStep } from "./OnboardingTour";
import { ConfirmDialog, useConfirm } from "@/components/workbench/ConfirmDialog";
import * as React from "react";
import * as Dialog from "@radix-ui/react-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import { LogOut, Plus, X } from "lucide-react";
import type { McpConnectionItem } from "@/api/settings";
import { workbenchApi as api, type ImportedStore, type McpInput, type ModelRole, type ModelSettings, type ModelView, type RagDocument, type RagDocumentDetail, type RagHealth } from "@/api/workbench";

function StoreManager({ labels, onChange, onDemo }: { onDemo?: () => void; labels: Record<string, string>; onChange: () => void }) {
  const input = React.useRef<HTMLInputElement>(null);
  const confirm = useConfirm();
  const [stores, setStores] = React.useState<ImportedStore[]>([]);
  const [busy, setBusy] = React.useState(true);
  const [message, setMessage] = React.useState("");
  const [failed, setFailed] = React.useState(false);

  async function refresh() {
    setBusy(true);
    try {
      setStores(await api.listStores());
      setFailed(false);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const [demo, setDemo] = React.useState(false);
  React.useEffect(() => {
    if (!onDemo) void refresh();
  }, [onDemo]);
  React.useEffect(() => {
    if (!demo || !onDemo) return;
    const timer = window.setTimeout(onDemo, 900);
    return () => window.clearTimeout(timer);
  }, [demo, onDemo]);

  async function change(action: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await action());
      onChange();
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error && /[一-龥]/.test(error.message)
        ? error.message : "操作未完成，请检查网络后重试");
      setBusy(false);
    }
  }

  return (
    <section className="leading-relaxed tabular-nums">
      <h3 className="text-sm font-semibold text-[#161614]">导入经营数据</h3>
      <input hidden ref={input} type="file" accept=".csv,.xlsx" onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void change(async () => {
          const result = await api.importOperationsCsv(file);
          return "已导入 " + result.rows + " 条记录";
        });
      }} />
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" data-tour="import-data-btn" disabled={onDemo ? demo : busy}
          onClick={() => onDemo ? setDemo(true) : input.current?.click()}
          className="rounded bg-[#161614] px-3 py-2 text-white disabled:opacity-50">选择 CSV / Excel 导入</button>
        <button type="button" onClick={() => api.downloadOperationsTemplate()
          .catch(() => setMessage("下载失败，请检查登录状态后重试"))}
          className="rounded border border-[#D5D2C9] bg-white px-3 py-2 hover:bg-[#F2F0EB]">下载 CSV 模板</button>
      </div>
      <p role="status" className="mt-2 text-[#5C5B56]">{onDemo
        ? demo && "新手教程中已为你使用内置模拟店铺数据，正式使用时再上传你的真实日报即可"
        : message || (busy ? "正在处理……" : "")}</p>
      {demo && <div className="mt-4 rounded-lg border border-[#E6E4DD] bg-white p-3">
        <p className="font-medium">模拟店铺 · 春夏女装</p>
        <p className="mt-1 text-[#5C5B56]">法式连衣裙 · 月销量 128 件</p>
      </div>}
      {!busy && !failed && <p className="mt-5 border-b border-[#E6E4DD] pb-3 text-[#5C5B56]">
        共 {stores.length} 家店铺 · {stores.reduce((sum, row) => sum + row.product_count, 0)} 款商品
      </p>}
      {failed ? <button type="button" disabled={busy} className="underline" onClick={refresh}>
        店铺列表加载失败，点击重试
      </button> : !busy && !stores.length ? <p>暂无导入记录</p> :
        <ul className="divide-y divide-[#E6E4DD]">
          {stores.map(row => (
            <li key={row.store} className="flex items-center justify-between gap-2 py-2">
              <div className="min-w-0 break-words">
                <div className="font-medium">{row.store}</div>
                <div className="text-[#5C5B56]">
                  {row.platforms.map(name => labels[name] || name).join("、") || "平台未填"}
                  {"　"}{row.product_count} 款商品
                </div>
                <div className="text-[#5C5B56]">最近日期 {row.latest_day}</div>
              </div>
              <button type="button" disabled={busy} aria-label={"删除店铺数据 " + row.store}
                className="shrink-0 p-2 text-[#5C5B56] hover:text-[#B83B2A] disabled:opacity-50"
                onClick={async () => {
                  if (!await confirm({ title: `删除「${row.store}」的经营记录？`, description: `共 ${row.row_count} 条记录，删除后无法恢复。` })) return;
                  void change(async () => {
                    const result = await api.deleteStore(row.store);
                    return "已删除 " + result.deleted_rows + " 条记录";
                  });
                }}>删除</button>
            </li>
          ))}
        </ul>}
    </section>
  );
}


const card = "rounded-lg border border-[#E6E4DD] bg-white p-4";
const field = "mt-1 w-full min-w-0 rounded border border-[#D5D2C9] bg-[#FBFAF7] px-2.5 py-2 text-sm text-[#161614] outline-none focus:border-[#0F5C43]";
const button = "rounded border border-[#D5D2C9] bg-white px-3 py-2 hover:bg-[#F2F0EB] disabled:opacity-50";
const primary = "rounded bg-[#161614] px-4 py-2 text-white hover:bg-[#353530] disabled:opacity-50";
const quiet = "text-[#5C5B56] hover:text-[#161614] disabled:opacity-50";

function ModelCard({ role, view, admin, onSaved }: {
  role: ModelRole; view: ModelView; admin: boolean; onSaved: (view: ModelView) => void;
}) {
  const confirm = useConfirm();
  const [url, setUrl] = React.useState(view.base_url);
  const [model, setModel] = React.useState(view.model);
  const [key, setKey] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState("");

  async function submit(action: "test" | "save" | "clear") {
    if (busy || !admin) return;
    if (action === "clear" && !await confirm({ title: "清空已保存的密钥？", description: "如已配置环境密钥，系统将自动使用。", confirmLabel: "确认清空" })) return;
    const payload = { role, base_url: url.trim(), model: model.trim(), api_key: key.trim() || undefined };
    setBusy(true);
    setMessage(action === "test" ? "正在测试连接…" : "正在保存…");
    try {
      if (action === "test") {
        setMessage((await api.testModelSettings(payload)).message);
      } else {
        const result = await api.saveModelSettings(action === "clear"
          ? { role, base_url: view.base_url, model: view.model, clear_key: true } : payload);
        const next = result[role];
        onSaved(next);
        setUrl(next.base_url);
        setModel(next.model);
        setKey("");
        setMessage(action === "clear" ? "已清除保存的密钥" : "设置已保存");
      }
    } catch {
      setMessage("操作未完成，请检查服务地址和网络后重试");
    } finally {
      setBusy(false);
    }
  }

  const roleTitles: Record<ModelRole, string> = {
    text_llm: "文本分析模型",
    vision_llm: "图片与视觉模型（视觉 API）",
    asr_llm: "语音识别模型（语音 API）",
  };

  return <section className={card}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-semibold">{roleTitles[role]}</h3>
      <span className={view.configured ? "text-[#0F5C43]" : "text-[#78766E]"}>{view.configured ? "已配置" : "未配置"}</span>
    </div>
    {admin && <fieldset disabled={busy} className="mt-4 grid min-w-0 gap-3 text-[#5C5B56]" onChange={() => setMessage("")}>
      <label>服务地址<input className={field} type="url" maxLength={300} value={url} onChange={e => setUrl(e.target.value)} /></label>
      <label>模型名<input className={field} maxLength={120} value={model} onChange={e => setModel(e.target.value)} /></label>
      <label>接口密钥<input className={field} type="password" autoComplete="new-password" maxLength={500}
        placeholder={view.api_key_masked || "填写密钥"} value={key} onChange={e => setKey(e.target.value)} /></label>
      {view.configured && <p>{view.source === "env" ? "使用环境密钥" : "使用已保存的密钥"}，留空保持不变</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        {view.source === "settings" && <button className="mr-auto text-[#A34834]" onClick={() => submit("clear")}>清除密钥</button>}
        <button className={button} onClick={() => submit("test")}>测试连接</button>
        <button className={primary} onClick={() => submit("save")}>保存</button>
      </div>
      {message && <p role="status">{message}</p>}
    </fieldset>}
  </section>;
}

function sourceInput(row: McpConnectionItem): McpInput {
  const { name, transport, endpoint, command, args, priority, enabled, market_source } = row;
  return { name, transport, endpoint, command, args, priority, enabled, market_source };
}

function SourceForm({ row, busy, cancel, save }: {
  row?: McpConnectionItem; busy: boolean; cancel: () => void; save: (data: McpInput) => void;
}) {
  const [url, setUrl] = React.useState(row?.endpoint || "");
  const [custom, setCustom] = React.useState(Boolean(row?.has_headers));
  const local = row?.transport === "stdio";
  return <form className={card} onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) || "").trim();
    const token = read("token");
    const data: McpInput = {
      ...(row ? sourceInput(row) : { transport: "streamable_http" }),
      name: read("name"), endpoint: url.trim(), priority: Number(read("priority")),
    };
    if (token) {
      data.api_key = custom ? "" : token;
      data.headers = custom ? { [read("header")]: token } : {};
    }
    save(data);
  }}>
    <h3 className="mb-3 text-sm font-semibold">{row ? "编辑采集源" : "新增采集源"}</h3>
    <fieldset disabled={busy} className="grid min-w-0 gap-3 text-[#5C5B56]">
      <label>名称<input className={field} name="name" required maxLength={120} defaultValue={row?.name} /></label>
      {!local && <>
        <label>服务地址<input type="url" required className={field} maxLength={2048} value={url} onChange={e => setUrl(e.target.value)} /></label>
        <label>鉴权方式<select className={field} value={custom ? "header" : "token"} onChange={e => setCustom(e.target.value === "header")}>
          <option value="token">访问令牌</option><option value="header">自定义请求头</option>
        </select></label>
        {custom && <label>请求头名称<input name="header" className={field} required /></label>}
        <label>{custom ? "请求头值" : "访问令牌"}<input name="token" className={field} type="password" autoComplete="new-password"
          placeholder={row && (row.has_api_key || row.has_headers) && row.endpoint === url.trim() ? "已配置，留空保持不变" : "按需填写"} /></label>
        {row && (row.has_api_key || row.has_headers) && <p>{row.endpoint !== url.trim()
          ? "地址已更改，请重新填写鉴权信息。" : "填写新值会替换原令牌和全部鉴权请求头。"}</p>}
      </>}
      <label>优先级（数字越小越优先）<input className={field} name="priority" type="number" required min={1} max={1000000} defaultValue={row?.priority ?? 10} /></label>
      <div className="flex justify-end gap-2">
        <button type="button" className={button} onClick={cancel}>取消</button>
        <button className={primary}>保存</button>
      </div>
    </fieldset>
  </form>;
}

function CacheStrip({ admin }: { admin: boolean }) {
  const confirm = useConfirm();
  const [count, setCount] = React.useState<number>();
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState("");
  async function refresh() {
    setMessage("");
    try {
      setCount((await api.getCacheStats()).count);
    } catch {
      setMessage("缓存统计加载失败");
    }
  }
  React.useEffect(() => { void refresh(); }, []);
  async function clear() {
    if (!await confirm({ title: "清空商品缓存？", description: "将清空所有商品详情、评论和识图缓存，下次查询可能消耗积分。", confirmLabel: "确认清空" })) return;
    setBusy(true);
    try {
      const result = await api.clearCache();
      setCount(0);
      setMessage("已清空 " + result.cleared + " 件商品缓存");
    } catch {
      setMessage("清空失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }
  return <section className="mt-auto border-t border-[#E6E4DD] pt-4">
    <div className="flex items-center justify-between">
      <h3 className="font-semibold">本地商品缓存</h3>
      {admin && <button disabled={busy || !count} className="text-[#A34834] disabled:opacity-50" onClick={clear}>清空缓存</button>}
    </div>
    {count !== undefined && <p className="mt-1 text-[#5C5B56]">已缓存 {count} 件单品详情与评论 · 命中不扣积分</p>}
    {message && <p role="status">{message} {count === undefined && <button className="underline" onClick={refresh}>重试</button>}</p>}
  </section>;
}

function Sources({ admin, onChange }: { admin: boolean; onChange: () => void }) {
  const confirm = useConfirm();
  const [rows, setRows] = React.useState<McpConnectionItem[]>();
  const [editing, setEditing] = React.useState<McpConnectionItem | "new">();
  const [tests, setTests] = React.useState<Record<number, boolean>>({});
  const [message, setMessage] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  async function load() {
    setMessage("");
    try {
      setRows(await api.listMcp());
    } catch {
      setMessage("采集源加载失败");
    }
  }
  React.useEffect(() => { void load(); }, []);

  async function change(action: () => Promise<unknown>) {
    setBusy(true);
    setMessage("");
    try {
      await action();
      setEditing(undefined);
      setTests({});
      setRows(undefined);
      onChange();
      await load();
    } catch {
      setMessage("操作未完成，请检查名称、地址和鉴权信息后重试");
    } finally {
      setBusy(false);
    }
  }

  async function test(row: McpConnectionItem) {
    setBusy(true);
    setMessage("正在测试「" + row.name + "」…");
    let ok = false;
    try {
      ok = (await api.testMcp(row.id)).ok;
    } catch {
      ok = false;
    }
    setTests(prev => ({ ...prev, [row.id]: ok }));
    setMessage("「" + row.name + "」" + (ok ? "连接成功" : "连接失败，请检查地址和鉴权信息"));
    setBusy(false);
  }

  return <>
    {admin && rows && !editing && <button className={button + " flex items-center justify-center gap-1"} disabled={busy}
      onClick={() => { setMessage(""); setEditing("new"); }}><Plus size={14} />新增采集源</button>}
    {admin && editing && <SourceForm busy={busy} row={editing === "new" ? undefined : editing}
      cancel={() => { setEditing(undefined); setMessage(""); }}
      save={data => change(() => editing === "new" ? api.createMcp(data) : api.updateMcp(editing.id, data))} />}
    {message && <p role="status" className="break-words text-[#5C5B56]">{message} {!rows && <button className="underline" onClick={load}>重试</button>}</p>}
    {!rows && !message && <p>正在读取采集源…</p>}
    {rows?.length === 0 && !editing && <p className="text-[#5C5B56]">暂无采集源</p>}
    {rows?.map(row => {
      const failed = tests[row.id] === false;
      const status = !row.enabled ? "已停用" : failed ? "连接失败" : tests[row.id] ? "已连通" : "已启用";
      return <section className={card} key={row.id}>
        <div className="flex items-center justify-between gap-3">
          <h3 className="[overflow-wrap:anywhere] text-sm font-semibold">{row.name}</h3>
          <span className="flex shrink-0 items-center gap-1.5 text-[#5C5B56]">
            <span className={"size-2 rounded-full " + (!row.enabled ? "bg-[#AAA79F]" : failed ? "bg-[#B54D37]" : "bg-[#0F5C43]")} />{status}
          </span>
        </div>
        <p className="mt-1 text-[#5C5B56]">优先级 {row.priority}</p>
        {admin && <fieldset disabled={busy || !!editing} className="mt-3 flex flex-wrap items-center gap-4 border-t border-[#E6E4DD] pt-3">
          <button role="switch" aria-checked={row.enabled} aria-label={"启用" + row.name} className="mr-auto flex items-center gap-2 disabled:opacity-50"
            onClick={() => change(() => api.updateMcp(row.id, { ...sourceInput(row), enabled: !row.enabled }))}>
            <span className={"flex h-4 w-7 rounded-full p-0.5 " + (row.enabled ? "justify-end bg-[#0F5C43]" : "bg-[#AAA79F]")}>
              <span className="size-3 rounded-full bg-white" />
            </span>{row.enabled ? "停用" : "启用"}
          </button>
          <button className={quiet} onClick={() => test(row)}>测试连通</button>
          <button className={quiet} onClick={() => { setMessage(""); setEditing(row); }}>编辑</button>
          <button className="text-[#A34834] disabled:opacity-50" onClick={async () => {
            if (await confirm({ title: `删除采集源「${row.name}」？` })) void change(() => api.deleteMcp(row.id));
          }}>删除</button>
        </fieldset>}
      </section>;
    })}
    <CacheStrip admin={admin} />
  </>;
}

interface DrawerProps {
  activeTab: string;
  onTabChange: (value: string) => void;
  tourStep?: TourStep;
  onDemo: () => void;
  onRestartTour: () => void;
  children?: React.ReactNode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  account: string;
  labels: Record<string, string>;
  logoutDisabled: boolean;
  onLogout: () => void;
  onChange: () => void;
}

export function SettingsDrawer({ open, onOpenChange, ...props }: DrawerProps) {
  return <Dialog.Root open={open} onOpenChange={onOpenChange}>
    <Dialog.Portal>
      {!props.children && <Dialog.Overlay className="wb-drawer-overlay fixed inset-0 z-30 bg-black/20" />}
      <Dialog.Content aria-describedby={undefined}
        style={props.children ? { animation: "none" } : undefined}
        onOpenAutoFocus={event => { if (props.children) event.preventDefault(); }}
        onCloseAutoFocus={event => { if (props.tourStep) event.preventDefault(); }}
        className="wb-drawer-panel fixed inset-y-0 right-0 z-40 flex w-full max-w-[460px] flex-col border-l border-[#E6E4DD] bg-[#FAF9F6] text-xs leading-relaxed text-[#161614]">
        <div className="flex items-center justify-between px-5 pb-3 pt-6">
          <Dialog.Title className="text-base font-semibold">数据源与设置</Dialog.Title>
          <Dialog.Close aria-label="关闭" className="p-1 text-[#5C5B56]"><X size={16} strokeWidth={1.6} /></Dialog.Close>
        </div>
        <ConfirmDialog><SettingsTabs {...props} /></ConfirmDialog>
        <footer className="flex shrink-0 items-center justify-between gap-4 border-t border-[#E6E4DD] bg-white px-5 py-4 text-[#5C5B56]">
          <span className="truncate">当前账号　{props.account}</span>
          <button type="button" className="ml-auto shrink-0 py-1 hover:text-[#0F5C43]" onClick={props.onRestartTour}>新手引导</button>
          <button disabled={props.logoutDisabled} onClick={props.onLogout} className="flex shrink-0 items-center gap-1 hover:text-[#A34834] disabled:opacity-50">
            <LogOut size={14} strokeWidth={1.6} />退出
          </button>
        </footer>
        {props.children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

const tabs = ["我的店铺", "知识库", "模型与 API", "采集源（MCP）"];
const panel = "wb-scroll min-h-0 flex-1 overflow-y-auto p-5 data-[state=active]:flex flex-col gap-4";

function KnowledgeManager() {
  const input = React.useRef<HTMLInputElement>(null);
  const confirm = useConfirm();
  const [health, setHealth] = React.useState<RagHealth>();
  const [docs, setDocs] = React.useState<RagDocument[]>([]);
  const [busy, setBusy] = React.useState(true);
  const [message, setMessage] = React.useState("");
  const [failed, setFailed] = React.useState(false);
  const [previewId, setPreviewId] = React.useState<number | null>(null);
  const [previewDoc, setPreviewDoc] = React.useState<RagDocumentDetail | null>(null);
  const [previewLoading, setPreviewLoading] = React.useState(false);

  async function togglePreview(docId: number) {
    if (previewId === docId) {
      setPreviewId(null);
      setPreviewDoc(null);
      return;
    }
    setPreviewId(docId);
    setPreviewDoc(null);
    setPreviewLoading(true);
    try {
      setPreviewDoc(await api.getRagDocument(docId));
    } catch {
      setMessage("文档内容读取失败，请稍后重试");
      setPreviewId(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  async function refresh() {
    setBusy(true);
    try {
      const [h, list] = await Promise.all([api.getRagHealth(), api.listRagDocuments(true)]);
      setHealth(h);
      setDocs(list);
      setFailed(false);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  React.useEffect(() => { void refresh(); }, []);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await action());
      await refresh();
    } catch (error) {
      setMessage(error instanceof Error && /[一-龥]/.test(error.message)
        ? error.message : "操作未完成，请检查文件格式与网络后重试");
      setBusy(false);
    }
  }

  const userDocs = docs.filter(d => !d.readonly && d.namespace !== "system" && d.namespace !== "domain");
  const builtinDocs = docs.filter(d => d.readonly || d.namespace === "system" || d.namespace === "domain");
  const degraded = Boolean(health?.degraded_reason);

  return (
    <div className="space-y-4 leading-relaxed tabular-nums">
      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-[#161614]">检索状态</h3>
          {health && (
            <span className={degraded ? "text-[#B83B2A]" : health.mode === "vector" ? "text-[#0F5C43]" : "text-[#5C5B56]"}>
              {health.status_label}
            </span>
          )}
        </div>
        {failed ? (
          <button type="button" disabled={busy} className="mt-2 underline" onClick={refresh}>
            知识库状态读取失败，点击重试
          </button>
        ) : health ? (
          <p className="mt-2 text-[#5C5B56]">
            我的资料 {health.document_count} 份 · 共 {health.chunk_count} 个片段；内置知识包 {builtinDocs.length} 份。
            {degraded && <span className="mt-1 block text-[#B83B2A]">降级原因：{health.degraded_reason}</span>}
          </p>
        ) : (
          <p className="mt-2 text-[#5C5B56]">正在读取知识库状态…</p>
        )}
      </section>

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-[#161614]">我的业务资料</h3>
          <button
            type="button"
            disabled={busy}
            onClick={() => input.current?.click()}
            className={primary}
          >
            上传文档
          </button>
        </div>
        <p className="mt-1.5 text-[#5C5B56]">
          支持 MD、TXT、PDF、DOCX、CSV、XLSX（单文件不超过 10 MB）。上传后仅对当前账号可见，AI 会在相关问题时自动检索参考。
        </p>
        <input
          hidden
          ref={input}
          type="file"
          accept=".md,.txt,.pdf,.docx,.csv,.xlsx"
          onChange={event => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) {
              void run(async () => {
                const res = await api.uploadRagDocument(file);
                return res.existing
                  ? `「${res.name}」已存在于知识库（${res.chunks} 个片段）`
                  : `已上传「${res.name}」，切分为 ${res.chunks} 个片段`;
              });
            }
          }}
        />
        {message && <p role="status" className="mt-2 text-[#0F5C43]">{message}</p>}
        {!busy && !userDocs.length ? (
          <p className="mt-3 text-[#8A8882]">暂无自定义资料，你可以上传店铺 SOP、选品规范或品牌手册。</p>
        ) : (
          <ul className="mt-3 divide-y divide-[#E6E4DD]">
            {userDocs.map(doc => (
              <li key={doc.id} className="py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0 break-words">
                    <div className="font-medium text-[#161614]">{doc.name}</div>
                    <div className="text-[#5C5B56]">{doc.chunk_count} 个片段</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void togglePreview(doc.id)}
                      className="px-2 py-1 text-[#0F5C43] hover:underline"
                    >
                      {previewId === doc.id ? "收起" : "查看"}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={"删除知识文档 " + doc.name}
                      className="px-2 py-1 text-[#5C5B56] hover:text-[#B83B2A] disabled:opacity-50"
                      onClick={async () => {
                        if (!await confirm({ title: `删除「${doc.name}」？`, description: "删除后将同步移除该文档的检索片段，无法恢复。" })) return;
                        if (previewId === doc.id) {
                          setPreviewId(null);
                          setPreviewDoc(null);
                        }
                        void run(async () => {
                          await api.deleteRagDocument(doc.id);
                          return `已删除「${doc.name}」`;
                        });
                      }}
                    >
                      删除
                    </button>
                  </div>
                </div>
                {previewId === doc.id && (
                  <div className="wb-scroll mt-2.5 max-h-60 space-y-2 overflow-y-auto rounded-lg border border-[#ECEAE3] bg-[#FAF9F6] p-3 text-[#3E3D39]">
                    {previewLoading ? (
                      <p className="text-[#8A8882]">正在读取片段内容…</p>
                    ) : previewDoc?.chunks.length ? (
                      previewDoc.chunks.map(chunk => (
                        <div key={chunk.position} className="whitespace-pre-wrap break-words border-b border-[#ECEAE3] pb-2 last:border-0 last:pb-0">
                          {chunk.content}
                        </div>
                      ))
                    ) : (
                      <p className="text-[#8A8882]">暂无可读片段</p>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={card}>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-[#161614]">系统内置知识包</h3>
          <span className="rounded bg-[#F4F3EE] px-2 py-0.5 text-[11px] text-[#5C5B56]">只读</span>
        </div>
        <p className="mt-1.5 text-[#5C5B56]">
          随系统自动维护的工作台说明、数据口径边界与电商经营方法论。
        </p>
        <ul className="mt-3 divide-y divide-[#E6E4DD]">
          {builtinDocs.map(doc => (
            <li key={doc.id} className="py-2">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0 break-words">
                  <div className="font-medium text-[#161614]">{doc.name.replace(/\.md$/i, "")}</div>
                  <div className="text-[#5C5B56]">
                    {doc.namespace === "system" ? "系统说明" : "经营方法论"} · {doc.chunk_count} 个片段
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void togglePreview(doc.id)}
                  className="shrink-0 px-2 py-1 text-[#0F5C43] hover:underline"
                >
                  {previewId === doc.id ? "收起" : "查看"}
                </button>
              </div>
              {previewId === doc.id && (
                <div className="wb-scroll mt-2.5 max-h-60 space-y-2 overflow-y-auto rounded-lg border border-[#ECEAE3] bg-[#FAF9F6] p-3 text-[#3E3D39]">
                  {previewLoading ? (
                    <p className="text-[#8A8882]">正在读取片段内容…</p>
                  ) : previewDoc?.chunks.length ? (
                    previewDoc.chunks.map(chunk => (
                      <div key={chunk.position} className="whitespace-pre-wrap break-words border-b border-[#ECEAE3] pb-2 last:border-0 last:pb-0">
                        {chunk.content}
                      </div>
                    ))
                  ) : (
                    <p className="text-[#8A8882]">暂无可读片段</p>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function SettingsTabs({ labels, onChange, activeTab, onTabChange, tourStep, onDemo }:
  Pick<DrawerProps, "labels" | "onChange" | "activeTab" | "onTabChange" | "tourStep" | "onDemo">) {
  const [models, setModels] = React.useState<ModelSettings>();
  const [failed, setFailed] = React.useState(false);
  async function load() {
    setFailed(false);
    try {
      setModels(await api.getModelSettings());
    } catch {
      setFailed(true);
    }
  }
  React.useEffect(() => { void load(); }, []);
  const retry = failed && <button className="text-left underline" onClick={load}>权限和模型设置读取失败，点击重试</button>;
  return <Tabs.Root value={activeTab} onValueChange={onTabChange} className="flex min-h-0 flex-1 flex-col">
    <Tabs.List data-tour="settings-tabs-list" aria-label="设置分类" className="flex shrink-0 justify-between border-b border-[#E6E4DD] px-5">
      {tabs.map(tab => <Tabs.Trigger disabled={tourStep === 3 && tab !== tabs[2] && tab !== tabs[3]} key={tab} value={tab}
        className="-mb-px border-b-2 border-transparent py-3 text-[#5C5B56] data-[state=active]:border-[#161614] data-[state=active]:font-semibold data-[state=active]:text-[#161614]">{tab}</Tabs.Trigger>)}
    </Tabs.List>
    <Tabs.Content value={tabs[0]} className={panel}><StoreManager onDemo={tourStep === 2 ? onDemo : undefined} labels={labels} onChange={onChange} /></Tabs.Content>
    <Tabs.Content value={tabs[1]} className={panel}><KnowledgeManager /></Tabs.Content>
    <Tabs.Content value={tabs[2]} className={panel}>
      {retry}
      {!models && !failed && <p>正在读取模型设置…</p>}
      {models && !models.can_edit && <p className="text-[#5C5B56]">仅管理员可修改全局密钥</p>}
      {models && (["text_llm", "vision_llm", "asr_llm"] as const).map(role =>
        models[role] ? <ModelCard key={role} role={role} view={models[role]} admin={models.can_edit}
          onSaved={view => setModels(prev => prev && { ...prev, [role]: view })} /> : null)}
    </Tabs.Content>
    <Tabs.Content value={tabs[3]} className={panel}>
      {retry}
      <Sources admin={models?.can_edit === true} onChange={onChange} />
    </Tabs.Content>
  </Tabs.Root>;
}
