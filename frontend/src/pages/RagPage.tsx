import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowUp,
  BookOpen,
  FileText,
  Globe,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import {
  aiWorkspaceApi,
  type RagChatResponse,
  type RagSourceItem,
} from "@/api/aiWorkspace";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn, formatNumber } from "@/lib/utils";

export function RagPage() {
  const qc = useQueryClient();
  const [mode, setMode] = React.useState<"chat" | "search">("chat");
  const [query, setQuery] = React.useState("");
  const [chatResult, setChatResult] = React.useState<RagChatResponse | null>(null);
  const [searchResults, setSearchResults] = React.useState<RagSourceItem[]>([]);
  const [uploadOpen, setUploadOpen] = React.useState(false);
  const [uploadFile, setUploadFile] = React.useState<File | null>(null);
  const [wechatOpen, setWechatOpen] = React.useState(false);
  const [wechatUrl, setWechatUrl] = React.useState("");
  const [notice, setNotice] = React.useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    staleTime: 30_000,
  });

  const healthQuery = useQuery({
    queryKey: ["rag-health"],
    queryFn: aiWorkspaceApi.getRagHealth,
  });

  const docsQuery = useQuery({
    queryKey: ["rag-documents"],
    queryFn: aiWorkspaceApi.listRagDocuments,
  });

  const chatMutation = useMutation({
    mutationFn: (q: string) => aiWorkspaceApi.chatRag(q),
    onSuccess: (res) => {
      setChatResult(res);
      setNotice(null);
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "问答失败" }),
  });

  const searchMutation = useMutation({
    mutationFn: (q: string) => aiWorkspaceApi.searchRag(q),
    onSuccess: (res) => {
      setSearchResults(res);
      setNotice(null);
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "检索失败" }),
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => aiWorkspaceApi.uploadRagDocument(file),
    onSuccess: () => {
      setUploadOpen(false);
      setUploadFile(null);
      setNotice({ type: "ok", text: "文档已上传并完成切分入库" });
      qc.invalidateQueries({ queryKey: ["rag-health"] });
      qc.invalidateQueries({ queryKey: ["rag-documents"] });
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "上传失败" }),
  });

  const wechatMutation = useMutation({
    mutationFn: (url: string) => aiWorkspaceApi.importWechatArticle(url),
    onSuccess: () => {
      setWechatOpen(false);
      setWechatUrl("");
      setNotice({ type: "ok", text: "公众号文章已采集入库" });
      qc.invalidateQueries({ queryKey: ["rag-health"] });
      qc.invalidateQueries({ queryKey: ["rag-documents"] });
    },
    onError: (err) =>
      setNotice({ type: "err", text: err instanceof Error ? err.message : "导入失败" }),
  });

  const deleteMutation = useMutation({
    mutationFn: (docId: number) => aiWorkspaceApi.deleteRagDocument(docId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["rag-health"] });
      qc.invalidateQueries({ queryKey: ["rag-documents"] });
    },
  });

  const handleRun = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = query.trim();
    if (!cleaned) return;
    if (mode === "chat") chatMutation.mutate(cleaned);
    else searchMutation.mutate(cleaned);
  };

  const health = healthQuery.data;
  const docs = docsQuery.data ?? [];

  return (
    <AppShell
      title="业务知识库"
      status={statusQuery.data}
      headerRight={
        <>
          <span className="hidden text-xs text-muted-foreground tabular-nums sm:inline">
            {health
              ? `${formatNumber(health.document_count)} 篇文档 · ${formatNumber(health.chunk_count)} 分片 · ${health.mode}`
              : "知识库加载中…"}
          </span>
          <Button variant="outline" size="default" onClick={() => setWechatOpen(true)}>
            <Globe className="h-3.5 w-3.5" />
            导入公众号
          </Button>
          <Button size="default" onClick={() => setUploadOpen(true)}>
            <Upload className="h-3.5 w-3.5" />
            上传文档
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

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,1fr)_340px] lg:gap-10">
        {/* Left: Knowledge Q&A & Semantic Search (Slite style) */}
        <section className="min-w-0 space-y-5">
          <div className="flex items-center justify-between">
            <div className="inline-flex rounded-lg bg-surface-subtle p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setMode("chat")}
                className={cn(
                  "rounded-md px-3 py-1 font-medium cursor-pointer",
                  mode === "chat"
                    ? "bg-surface text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                知识库问答
              </button>
              <button
                type="button"
                onClick={() => setMode("search")}
                className={cn(
                  "rounded-md px-3 py-1 font-medium cursor-pointer",
                  mode === "search"
                    ? "bg-surface text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                原文片段检索
              </button>
            </div>
          </div>

          <form
            onSubmit={handleRun}
            className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3 py-2 focus-within:border-border-strong"
          >
            {mode === "search" ? (
              <Search className="h-4 w-4 text-muted-foreground shrink-0" />
            ) : (
              <BookOpen className="h-4 w-4 text-muted-foreground shrink-0" />
            )}
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={
                mode === "chat"
                  ? "向企业运营 SOP、售后规范、商品手册提问…"
                  : "输入关键词检索知识库切分原文…"
              }
              className="h-8 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            />
            <Button
              type="submit"
              size="icon"
              disabled={
                !query.trim() || chatMutation.isPending || searchMutation.isPending
              }
              className="h-7 w-7 rounded-lg"
            >
              <ArrowUp className="h-4 w-4" />
            </Button>
          </form>

          {mode === "chat" ? (
            chatMutation.isPending ? (
              <div className="py-10 text-xs text-muted-foreground animate-pulse">
                正在检索知识库并生成溯源回答…
              </div>
            ) : chatResult ? (
              <div className="space-y-5 pt-2">
                <div className="whitespace-pre-wrap text-[13.5px] leading-7 text-foreground">
                  {chatResult.answer}
                </div>
                {chatResult.sources.length > 0 && (
                  <div className="border-t border-border-subtle pt-4">
                    <div className="mb-2.5 text-xs font-semibold text-foreground">
                      引用溯源（{chatResult.sources.length}）
                    </div>
                    <div className="divide-y divide-border-subtle">
                      {chatResult.sources.map((s, i) => (
                        <div key={i} className="py-2.5 text-xs">
                          <div className="flex items-center justify-between text-foreground">
                            <span className="font-medium">
                              {s.source} · 片段 #{s.chunk_index}
                            </span>
                            <span className="tabular-nums text-muted-foreground">
                              相关度 {s.score.toFixed(2)}
                            </span>
                          </div>
                          <p className="mt-1 line-clamp-3 text-muted-foreground leading-relaxed">
                            {s.snippet}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="py-14 text-center text-xs text-muted-foreground">
                上传运营 SOP、品牌手册或导入公众号文章后，可在此直接提问并获取带出处溯源的答案。
              </div>
            )
          ) : searchMutation.isPending ? (
            <div className="py-10 text-xs text-muted-foreground animate-pulse">
              正在检索知识库原文…
            </div>
          ) : searchResults.length > 0 ? (
            <div className="divide-y divide-border-subtle border-t border-border-subtle">
              {searchResults.map((item, i) => (
                <div key={i} className="py-3.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">
                      {item.source} · 片段 #{item.chunk_index}
                    </span>
                    <span className="tabular-nums text-muted-foreground">
                      得分 {item.score.toFixed(2)}
                    </span>
                  </div>
                  <p className="mt-1.5 leading-relaxed text-foreground-secondary">
                    {item.snippet}
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <div className="py-14 text-center text-xs text-muted-foreground">
              输入关键词以查看命中的知识库原文片段与相关度得分。
            </div>
          )}
        </section>

        {/* Right: Document Inventory Rail */}
        <aside className="border-t border-border-subtle pt-6 lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-[13px] font-semibold text-foreground">
              已入库文档（{docs.length}）
            </h2>
          </div>
          {docs.length === 0 ? (
            <div className="py-10 text-xs text-muted-foreground">
              暂无知识文档，点击右上角「上传文档」开始构建业务知识库。
            </div>
          ) : (
            <div className="divide-y divide-border-subtle">
              {docs.map((doc) => (
                <div
                  key={doc.id}
                  className="group flex items-start justify-between gap-2 py-2.5 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 font-medium text-foreground">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate">
                        {doc.filename || doc.title || `文档 #${doc.id}`}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted-foreground tabular-nums">
                      {doc.file_type || "doc"}
                      {doc.chunk_count != null ? ` · ${doc.chunk_count} 分片` : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => deleteMutation.mutate(doc.id)}
                    className="opacity-0 group-hover:opacity-100 rounded p-1 text-muted-foreground hover:text-danger cursor-pointer"
                    title="删除文档"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>

      {/* Upload Dialog */}
      <Dialog open={uploadOpen} onOpenChange={setUploadOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>上传业务知识文档</DialogTitle>
            <DialogDescription>
              支持 PDF、DOCX、TXT、Markdown、CSV、XLSX，上传后自动切分并建索引。
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (uploadFile) uploadMutation.mutate(uploadFile);
            }}
            className="space-y-4"
          >
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-border-strong bg-surface-subtle/40 px-4 py-8 text-center hover:bg-surface-hover">
              <Upload className="mb-2 h-5 w-5 text-foreground" />
              <span className="text-sm font-medium text-foreground">
                {uploadFile ? uploadFile.name : "点击选择文档文件"}
              </span>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
                className="hidden"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setUploadOpen(false)}
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={!uploadFile || uploadMutation.isPending}
              >
                {uploadMutation.isPending ? "上传入库中…" : "确认上传"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Import WeChat Dialog */}
      <Dialog open={wechatOpen} onOpenChange={setWechatOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>导入微信公众号文章</DialogTitle>
            <DialogDescription>
              粘贴公众号文章链接，系统将自动提取正文并入库。
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (wechatUrl.trim()) wechatMutation.mutate(wechatUrl.trim());
            }}
            className="space-y-4"
          >
            <input
              type="url"
              required
              value={wechatUrl}
              onChange={(e) => setWechatUrl(e.target.value)}
              placeholder="https://mp.weixin.qq.com/s/..."
              className="h-9 w-full rounded-lg border border-border bg-surface px-3 text-sm outline-none focus:border-foreground"
            />
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setWechatOpen(false)}
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={!wechatUrl.trim() || wechatMutation.isPending}
              >
                {wechatMutation.isPending ? "导入中…" : "开始导入"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
