import * as React from "react";
import { ChevronDown, ChevronRight, X } from "lucide-react";

import type { Playbook, RunPermissions } from "../../api/workbench";

export type PermissionKey = "allow_live_mcp" | "allow_paid_detail" | "allow_paid_reviews" | "allow_vision";

export interface PlanGateState {
  custom: string[];
  draft: string;
  warning?: string;
  terms: string[];
  selected: string[];
  focuses: string[];
  focus: string;
  permissions: RunPermissions;
  searchKeyword: string;
  originalKeyword: string;
  strippedModel: boolean;
}

const PLATFORM_LABELS: Record<string, string> = {
  all: "全平台",
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  xiaohongshu: "小红书",
};

const PERMISSION_META: Record<PermissionKey, { title: string; note: string }> = {
  allow_live_mcp: {
    title: "联网检索行情与热销商品",
    note: "获取各平台最新行情与公开讨论，检索会消耗采集额度。",
  },
  allow_paid_detail: {
    title: "官方实时详情与高清主图",
    note: "淘宝、天猫每款约 24 积分，京东约 96 积分，抖音按实际用量计费。",
  },
  allow_paid_reviews: {
    title: "官方买家评论",
    note: "每款约 48 积分，抖音暂不支持官方评论。",
  },
  allow_vision: {
    title: "自动识别商品主图",
    note: "将主图发给视觉模型提取卖点与构图，可能消耗额度。",
  },
};

interface PlanConfirmBarProps {
  panelRef: React.RefObject<HTMLElement | null>;
  playbook: Playbook;
  gate: PlanGateState;
  editingSettings: boolean;
  tutorial?: boolean;
  saving: boolean;
  writing: boolean;
  unsaved: boolean;
  estimateText: string;
  onUpdate: (next: PlanGateState) => void;
  onAddKeywords: () => void;
  onConfirm: (localOnly: boolean) => void;
  onClose: () => void;
  onRetrySave: () => void;
}

export function PlanConfirmBar({
  panelRef,
  playbook,
  gate,
  editingSettings,
  tutorial,
  saving,
  writing,
  unsaved,
  estimateText,
  onUpdate,
  onAddKeywords,
  onConfirm,
  onClose,
  onRetrySave,
}: PlanConfirmBarProps) {
  const [advancedOpen, setAdvancedOpen] = React.useState(
    () => Boolean(tutorial) || gate.strippedModel || gate.selected.length > 0,
  );

  React.useEffect(() => {
    if (gate.strippedModel) setAdvancedOpen(true);
  }, [gate.strippedModel, playbook.id]);

  const title = editingSettings || tutorial ? "方案设置" : "新方案待确认";
  const platformLabel = PLATFORM_LABELS[playbook.target.platform || "all"] ?? "全平台";
  const paidEnabled = Boolean(gate.permissions.allow_paid_detail || gate.permissions.allow_paid_reviews);
  const allTerms = [...gate.terms, ...gate.custom];

  return (
    <section
      ref={panelRef}
      data-tour="plan-confirm-bar"
      style={tutorial ? { scrollMarginTop: "4rem" } : undefined}
      tabIndex={-1}
      aria-label={title}
      className="rounded-xl border border-[#DDDAD2] border-l-2 border-l-[#0F5C43] bg-[#FFFFFF] text-[13px] leading-relaxed text-[#161614] shadow-[0_6px_20px_rgba(22,22,20,0.06)]"
    >
      {/* 顶部摘要栏 */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#ECEAE3] px-5 py-3.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold text-[#161614]">{title}</h2>
          <span className="rounded-md bg-[#F4F3EE] px-2 py-0.5 text-xs text-[#5C5B56]">
            搜竞品词：{gate.searchKeyword || playbook.target.keyword || playbook.target.sku || "未设置"}
          </span>
          <span className="rounded-md bg-[#F4F3EE] px-2 py-0.5 text-xs text-[#5C5B56]">
            {platformLabel}
          </span>
          <span className="rounded-md bg-[#F4F3EE] px-2 py-0.5 text-xs text-[#5C5B56]">
            {playbook.blocks.length} 个模块
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen(prev => !prev)}
            className="inline-flex items-center gap-1 rounded-md border border-[#E6E4DD] bg-[#FAF9F6] px-2.5 py-1 text-xs text-[#5C5B56] transition-colors hover:border-[#D5D2C9] hover:text-[#161614]"
          >
            {advancedOpen ? (
              <ChevronDown aria-hidden="true" className="size-3.5" />
            ) : (
              <ChevronRight aria-hidden="true" className="size-3.5" />
            )}
            <span>进阶范围（细分词 / 侧重）</span>
            {gate.selected.length > 0 && (
              <span className="ml-0.5 rounded bg-[#0F5C43]/10 px-1.5 text-[11px] font-medium text-[#0F5C43]">
                已选 {gate.selected.length}
              </span>
            )}
          </button>

          {editingSettings && (
            <>
              <p role="status" className="text-xs text-[#5C5B56]">
                {writing ? "正在保存……" : unsaved ? (
                  <>
                    保存失败
                    <button type="button" className="ml-2 underline" onClick={onRetrySave}>
                      重试保存
                    </button>
                  </>
                ) : "修改后自动保存"}
              </p>
              <button
                type="button"
                aria-label="关闭方案设置"
                onClick={onClose}
                className="rounded-md p-1.5 text-[#5C5B56] transition-colors hover:bg-[#F4F3EE] hover:text-[#161614]"
              >
                <X className="size-4" />
              </button>
            </>
          )}
        </div>
      </header>

      {/* 主体：左右双栏（左：主词与采集权限开关；右：额度与操作） */}
      <div className="grid grid-cols-1 gap-5 px-5 py-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(260px,0.65fr)]">
        <fieldset disabled={saving} className="min-w-0 space-y-3">
          {/* 外部搜竞品主词（可编辑，自动剥离款号时高亮提醒） */}
          <div className="rounded-lg border border-[#ECEAE3] bg-[#FAF9F6] p-3">
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="wb-external-keyword" className="shrink-0 text-xs font-medium text-[#161614]">
                外部搜竞品主词
              </label>
              <input
                id="wb-external-keyword"
                type="text"
                value={gate.searchKeyword}
                onChange={e => onUpdate({ ...gate, searchKeyword: e.target.value, warning: undefined })}
                placeholder="输入公开可搜的品类或商品名"
                className="min-w-[160px] flex-1 rounded-md border border-[#DFDDD6] bg-white px-2.5 py-1 text-xs text-[#161614] outline-none focus:border-[#0F5C43]"
              />
            </div>
            {gate.strippedModel && gate.originalKeyword && (
              <p className="mt-1.5 text-xs text-[#0F5C43]">
                已从「{gate.originalKeyword}」自动去掉内部款号，避免外部搜不到同款。店内对比仍保留原款名。
              </p>
            )}
          </div>

          {/* 权限开关 */}
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {(Object.keys(PERMISSION_META) as PermissionKey[]).map(key => {
              const checked = gate.permissions[key] ?? false;
              return (
                <label
                  key={key}
                  className={`flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2.5 transition-colors ${
                    checked
                      ? "border-[#0F5C43]/40 bg-[#0F5C43]/[0.03]"
                      : "border-[#ECEAE3] bg-[#FFFFFF] hover:bg-[#FAF9F6]"
                  }`}
                >
                  <input
                    type="checkbox"
                    className="mt-0.5 accent-[#0F5C43]"
                    checked={checked}
                    onChange={e =>
                      onUpdate({
                        ...gate,
                        permissions: { ...gate.permissions, [key]: e.target.checked },
                      })
                    }
                  />
                  <span className="min-w-0">
                    <span className="block text-xs font-medium text-[#161614]">{PERMISSION_META[key].title}</span>
                    <span className="mt-0.5 block text-[11px] leading-relaxed text-[#5C5B56]">
                      {PERMISSION_META[key].note}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        {/* 右侧：预算摘要与确认操作 */}
        <div className="flex flex-col justify-between gap-4 rounded-lg border border-[#ECEAE3] bg-[#FAF9F6] p-4">
          <div className="space-y-3">
            <div className="text-xs font-medium text-[#161614]">采集额度与单品数</div>
            {paidEnabled ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2 text-xs text-[#5C5B56]">
                  <span>核心单品数</span>
                  <div className="inline-flex rounded-md border border-[#E6E4DD] bg-white p-0.5">
                    {([1, 2] as const).map(n => (
                      <button
                        type="button"
                        key={n}
                        aria-pressed={(gate.permissions.paid_item_limit ?? 2) === n}
                        onClick={() =>
                          onUpdate({
                            ...gate,
                            permissions: { ...gate.permissions, paid_item_limit: n },
                          })
                        }
                        className="rounded px-2.5 py-1 text-xs font-medium text-[#5C5B56] aria-pressed:bg-[#161614] aria-pressed:text-white"
                      >
                        {n} 款
                      </button>
                    ))}
                  </div>
                </div>
                <p className="text-xs leading-relaxed text-[#5C5B56]">
                  {estimateText} 命中本地缓存不扣积分。
                </p>
              </div>
            ) : (
              <p className="text-xs leading-relaxed text-[#5C5B56]">
                当前仅做列表检索（未开启付费详情与评论），命中本地缓存消耗 0 积分。
              </p>
            )}
          </div>

          {!editingSettings && (
            <div className="space-y-2 border-t border-[#E6E4DD] pt-3">
              <button
                type="button"
                disabled={saving}
                onClick={() => onConfirm(false)}
                className="w-full rounded-lg bg-[#0F5C43] px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-[#0B4A35] active:scale-[0.98] disabled:opacity-50"
              >
                {saving ? "正在保存……" : "确认并保存设置"}
              </button>
              <div className="flex items-center justify-between gap-2 pt-0.5 text-xs">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => onConfirm(true)}
                  className="text-[#5C5B56] transition-colors hover:text-[#161614] disabled:opacity-50"
                >
                  仅用本地数据
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={onClose}
                  className="text-[#8A8882] transition-colors hover:text-[#161614] disabled:opacity-50"
                >
                  {tutorial ? "关闭" : "暂不调整"}
                </button>
              </div>
              <p className="text-[11px] text-[#8A8882]">
                保存后不会自动运行，你可以随时点右上角「运行方案」。
              </p>
            </div>
          )}
        </div>
      </div>

      {/* 折叠区：进阶范围（追加细分词 + 分析侧重） */}
      {advancedOpen && (
        <fieldset disabled={saving} className="space-y-3 border-t border-[#ECEAE3] bg-[#FAF9F6]/60 px-5 py-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="text-xs font-semibold text-[#161614]">追加细分词（可选，最多 3 个）</span>
              <span className="ml-2 text-xs text-[#8A8882]">
                未勾选时只查主词「{gate.searchKeyword || playbook.target.keyword || playbook.target.sku}」
              </span>
            </div>
            {gate.focuses.length > 0 && (
              <label className="flex items-center gap-2 text-xs text-[#5C5B56]">
                <span>分析侧重</span>
                <select
                  value={gate.focus}
                  className="rounded-md border border-[#DFDDD6] bg-white px-2.5 py-1 text-xs text-[#161614]"
                  onChange={e => onUpdate({ ...gate, focus: e.target.value })}
                >
                  {gate.focuses.map(f => (
                    <option key={f}>{f}</option>
                  ))}
                </select>
              </label>
            )}
          </div>

          {allTerms.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {allTerms.map(term => {
                const checked = gate.selected.includes(term);
                const disabled = gate.selected.length >= 3 && !checked;
                return (
                  <div
                    key={term}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors ${
                      checked
                        ? "border-[#0F5C43] bg-[#0F5C43]/10 text-[#0F5C43]"
                        : "border-[#E6E4DD] bg-white text-[#3E3D39]"
                    }`}
                  >
                    <label className="flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        className="accent-[#0F5C43]"
                        checked={checked}
                        disabled={disabled}
                        onChange={e =>
                          onUpdate({
                            ...gate,
                            warning: undefined,
                            selected: e.target.checked
                              ? [...gate.selected, term]
                              : gate.selected.filter(t => t !== term),
                          })
                        }
                      />
                      <span>{term}</span>
                    </label>
                    {gate.custom.includes(term) && (
                      <button
                        type="button"
                        aria-label={"删除细分词" + term}
                        className="ml-1 text-[11px] text-[#8A8882] hover:text-[#B83B2A]"
                        onClick={() =>
                          onUpdate({
                            ...gate,
                            warning: undefined,
                            custom: gate.custom.filter(t => t !== term),
                            selected: gate.selected.filter(t => t !== term),
                          })
                        }
                      >
                        删除
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          <div className="flex max-w-md items-center gap-2">
            <input
              aria-label="自定义细分词"
              placeholder="补充细分词，多个词用逗号分隔"
              className="min-w-0 flex-1 rounded-md border border-[#DFDDD6] bg-white px-2.5 py-1.5 text-xs text-[#161614] outline-none focus:border-[#0F5C43]"
              value={gate.draft}
              onChange={e => onUpdate({ ...gate, draft: e.target.value, warning: undefined })}
              onKeyDown={e => {
                if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  onAddKeywords();
                }
              }}
            />
            <button
              type="button"
              disabled={!gate.draft.trim()}
              onClick={onAddKeywords}
              className="rounded-md border border-[#D5D2C9] bg-white px-3 py-1.5 text-xs text-[#161614] transition-colors hover:bg-[#F4F3EE] disabled:opacity-50"
            >
              添加
            </button>
          </div>
          {gate.warning && (
            <p role="alert" className="text-xs text-[#B83B2A]">
              {gate.warning}
            </p>
          )}
        </fieldset>
      )}
    </section>
  );
}
