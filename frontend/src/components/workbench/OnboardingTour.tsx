import * as React from "react";
import { LockKeyhole } from "lucide-react";

export type TourStep = "welcome" | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | "complete";

const steps = {
  welcome: {
    title: "欢迎来到 AURA 商品动向工作台",
    body: "这里以模块化积木为核心，不同模块的串行与并行组合，会产生完全不同的分析效果。接下来用几分钟，从准备数据、让 AI 搭方案、编排积木，一路走到真实运行。",
  },
  1: {
    target: "settings-btn", title: "打开「数据源与设置」",
    body: "点击右上角的设置，先看看在哪里导入店铺数据、配置模型 API 和采集源（MCP），为后面的分析做好准备。",
  },
  2: {
    target: "import-data-btn", title: "试着导入经营数据",
    feedback: "做得很好，你已经打开了数据源与设置中心",
    body: "平时你可以在这里上传店铺经营日报。现在点击高亮按钮试一试，这次用模拟数据，无需选择文件。",
  },
  3: {
    target: "settings-tabs-list", title: "认识模型与采集源",
    feedback: "很好，模拟店铺数据已经准备就绪",
    body: "模型 API 让 AI 能分析需求、识别截图和把语音转成文字。采集源（MCP）负责拉取跨平台实时行情。正式使用前，记得确认密钥有效、采集源已连通。",
  },
  4: {
    target: "composer-box", title: "告诉 AI 你想分析什么",
    feedback: "前置配置已经全部了解，接下来我们动手搭建第一套方案",
    body: "用自己的话描述需求。平时也可以按 Ctrl+V 粘贴商品截图，或点麦克风口述。这次先填入示例需求，再点发送，体验「法式连衣裙」的模拟对话。",
  },
  5: {
    target: "apply-draft-btn", title: "核对草案，再应用到画布",
    feedback: "干得漂亮，AI 已经根据你的目标整理好了方案草案",
    body: "AI 不会擅自覆盖画布。点击「应用到右侧工作台」，确认后这套编排才会在独立的新手示例方案中生效。",
  },
  6: {
    target: "add-module-btn", title: "像拼积木一样组合模块",
    feedback: "做得很好，4 个分析模块已经按阶段排布到右侧画布",
    body: "同一阶段的模块并行分析，下一阶段接着使用前面的结果。点「添加模块」再拼一个试试。自由使用时，还能拖动卡片左上角的把手重组阶段，比较不同组合的效果。",
  },
  7: {
    target: "header-tools", title: "找回结果，继续跟进",
    feedback: "太棒了，你已经掌握了积木式自由组合的核心用法",
    body: "每次运行的完整结果都会独立保存在「分析档案」，删除方案后仍可查看。日常盯竞品、写文案，可以打开「工具箱」。",
  },
  8: {
    target: "run-plan-btn", title: "亲手运行方案",
    feedback: "只差最后一步，现在来亲手跑通整套方案",
    body: "点击「运行方案」，系统会调用已连接的采集源（MCP），按阶段拉取行情并产出分析结果。",
  },
  complete: {
    title: "做得非常棒，你已经熟悉了 AURA 工作台的全部核心流程",
    body: "方案已启动，你可以留在画布上查看各阶段进度。以后想再练习，随时可以在「数据源与设置」底部重新开启新手引导。",
  },
};

interface Props {
  step: TourStep;
  menuOpen: boolean;
  toolsOpen: boolean;
  connected: boolean;
  showingSources: boolean;
  onSources: () => void;
  onFill: () => void;
  onContinue: () => void;
  onExit: () => void;
}

const dim = "pointer-events-auto absolute bg-[rgba(22,22,20,0.48)]";
const primary = "rounded-lg bg-[#0F5C43] px-4 py-2 text-sm font-medium text-white hover:bg-[#0B4935]";
const secondary = "rounded-lg border border-[#E6E4DD] px-4 py-2 text-sm hover:bg-[#F8F7F4]";

function placeCard(rect: DOMRect | undefined, width: number, height: number, drawer: boolean) {
  const vw = window.innerWidth, vh = window.innerHeight;
  const clamp = (pos: number, max: number) => Math.max(12, Math.min(pos, max - 12));
  if (!rect) return { left: (vw - width) / 2, top: (vh - height) / 2 };
  const leftEdge = drawer ? vw - 460 : rect.left;
  const top = clamp(rect.top + (rect.height - height) / 2, vh - height);
  if (leftEdge >= width + 28) return { top, left: leftEdge - width - 16 };
  if (vw - rect.right >= width + 28) return { top, left: rect.right + 16 };
  if (drawer) return { left: (vw - width) / 2, bottom: 12, maxHeight: Math.max(80, vh - rect.bottom - 100) };
  const below = vh - rect.bottom >= rect.top;
  return {
    left: clamp(rect.left + (rect.width - width) / 2, vw - width),
    top: below ? rect.bottom + 12 : undefined,
    bottom: below ? undefined : vh - rect.top + 12,
    maxHeight: Math.max(80, (below ? vh - rect.bottom : rect.top) - 24),
  };
}

export function OnboardingTour({ step, menuOpen, toolsOpen, connected, showingSources, onSources, onFill, onContinue, onExit }: Props) {
  const info = steps[step];
  const anchor = menuOpen ? "module-menu" : toolsOpen ? "close-tools" : "target" in info ? info.target : undefined;
  const card = React.useRef<HTMLElement>(null);
  const [layout, setLayout] = React.useState<{ rect?: DOMRect; style: React.CSSProperties }>();
  React.useLayoutEffect(() => {
    const panel = card.current;
    if (!panel) return;
    const target = anchor ? document.querySelector<HTMLElement>(`[data-tour="${anchor}"]`) : null;
    let frame = 0;
    function measure() {
      if (!panel) return;
      let rect = target?.getBoundingClientRect();
      if (rect && (rect.bottom <= 0 || rect.top >= window.innerHeight)) {
        target?.scrollIntoView({ block: "center", behavior: "instant" });
        rect = target?.getBoundingClientRect();
      }
      setLayout({ rect, style: placeCard(rect, panel.offsetWidth, panel.offsetHeight, step === 2 || step === 3) });
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    }
    function guard(event: Event) {
      const node = event.target as Node;
      if (panel?.contains(node) || target?.contains(node)) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.type === "focusin") panel?.focus({ preventScroll: true });
    }
    function keyboard(event: KeyboardEvent) {
      if (event.key !== "Tab") return;
      const selector = "button:enabled, textarea:enabled, [tabindex='0']";
      const items = [...(target?.matches(selector) ? [target] : []),
        ...Array.from(target?.querySelectorAll<HTMLElement>(selector) ?? []),
        ...Array.from(panel?.querySelectorAll<HTMLElement>("button:enabled") ?? [])]
        .filter(item => item.getClientRects().length);
      const index = items.indexOf(document.activeElement as HTMLElement);
      event.preventDefault();
      items[(index + (event.shiftKey ? -1 : 1) + items.length) % items.length]?.focus();
    }
    target?.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    if (anchor === "apply-draft-btn") {
      const chat = target?.closest(".wb-scroll");
      if (chat) chat.scrollTop = chat.scrollHeight;
    }
    panel.focus({ preventScroll: true });
    measure();
    const observer = new ResizeObserver(schedule);
    observer.observe(panel);
    if (target) observer.observe(target);
    if (target?.parentElement) observer.observe(target.parentElement);
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    document.addEventListener("focusin", guard, true);
    document.addEventListener("click", guard, true);
    document.addEventListener("keydown", keyboard, true);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("resize", schedule);
      window.removeEventListener("scroll", schedule, true);
      document.removeEventListener("focusin", guard, true);
      document.removeEventListener("click", guard, true);
      document.removeEventListener("keydown", keyboard, true);
    };
  }, [anchor, step]);

  const r = layout?.rect;
  const progress = typeof step === "number" ? step : step === "complete" ? 8 : 0;
  return <div className="pointer-events-none fixed inset-0 z-[100] overflow-hidden text-[#161614]">
    {r ? <>
      <div className={dim} style={{ top: 0, left: 0, right: 0, height: Math.max(0, r.top) }} />
      <div className={dim} style={{ inset: 0, top: r.bottom }} />
      <div className={dim} style={{ left: 0, top: r.top, width: Math.max(0, r.left), height: r.height }} />
      <div className={dim} style={{ right: 0, top: r.top, left: r.right, height: r.height }} />
      <div className="absolute rounded-lg outline-2 outline-solid outline-[#0F5C43]" style={{ left: r.left, top: r.top, width: r.width, height: r.height }} />
    </> : <div className={dim + " inset-0"} />}
    <section ref={card} tabIndex={-1} role="dialog" aria-labelledby="tour-title" style={layout?.style}
      className="pointer-events-auto absolute max-h-[calc(100dvh-24px)] w-[340px] max-w-[calc(100vw-24px)] space-y-4 overflow-y-auto overscroll-contain rounded-xl border border-[#E6E4DD] border-t-2 border-t-[#0F5C43] bg-white p-5 text-sm leading-6 tracking-normal shadow-[0_12px_40px_rgba(22,22,20,0.16)] outline-none">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium tabular-nums text-[#0F5C43]">新手引导{typeof step === "number" ? ` · 第 ${step} / 8 步` : step === "complete" ? " · 已完成" : ""}</span>
        <button type="button" onClick={onExit} className="py-1 text-[#5C5B56] hover:text-[#161614]">退出引导</button>
      </div>
      {"feedback" in info && <p className="rounded-md bg-[#F8F7F4] px-3 py-2 text-xs leading-5 text-[#0F5C43]">{info.feedback}</p>}
      <div className="space-y-2">
        <h2 id="tour-title" className="text-lg font-semibold leading-7">{info.title}</h2>
        <p className="text-[#5C5B56]">{step === 8 && !connected ? "当前未连接采集源（MCP）。点击「运行方案」，这次将仅使用本地数据，按阶段运行。" : info.body}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {step === "welcome" && <>
          <button className={primary} onClick={onContinue}>开始新手引导</button>
          <button className={secondary} onClick={onExit}>暂不需要</button>
        </>}
        {step === 3 && <>
          <button className={secondary} onClick={onSources}>{showingSources ? "查看模型与 API" : "查看采集源（MCP）"}</button>
          <button className={primary} onClick={onContinue}>都清楚了，进入工作台</button>
        </>}
        {step === 4 && <button className={primary} onClick={onFill}>一键填入示例需求</button>}
        {step === 6 && <button className={primary} onClick={onContinue}>我已了解模块组合，继续下一步</button>}
        {step === 7 && <button className={primary} onClick={onContinue}>明白了，准备运行方案</button>}
        {step === "complete" && <button className={primary} onClick={onExit}>留在当前方案继续查看</button>}
        {typeof step === "number" && ![3, 7].includes(step) && <p className="flex w-full items-center gap-2 text-xs leading-5 text-[#5C5B56]">
          <LockKeyhole size={16} aria-hidden />请完成高亮处操作以继续
        </p>}
      </div>
      <div className="h-1 overflow-hidden rounded-full bg-[#E6E4DD]">
        <div className="h-full bg-[#0F5C43]" style={{ width: `${progress * 12.5}%` }} />
      </div>
    </section>
  </div>;
}
