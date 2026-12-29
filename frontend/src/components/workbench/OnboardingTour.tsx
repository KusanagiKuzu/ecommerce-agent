import * as React from "react";
import { LockKeyhole } from "lucide-react";

export type TourStep = "welcome" | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | "complete";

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
    target: "composer-box", title: "试着分析一款连衣裙",
    body: "复制示例截图，在输入框按 Ctrl+V 粘贴。你也可以点麦克风语音输入，或直接填入示例文字。点发送查看模拟结果。",
  },
  5: {
    target: "apply-draft-btn", title: "核对草案，再应用到画布",
    feedback: "干得漂亮，AI 已经根据你的目标整理好了方案草案",
    body: "AI 不会擅自覆盖画布。点击「应用到右侧工作台」，确认后这套编排才会在独立的新手示例方案中生效。",
  },
  6: {
    target: "add-module-btn", title: "像拼积木一样组合模块",
    feedback: "做得很好，4 个分析模块已经按阶段排布到右侧画布",
    body: "点击「+ 添加模块」，从菜单里任选一个模块，亲手把它拼到画布上。",
  },
  7: {
    target: "stage-rail", title: "拖动模块，调整执行顺序",
    feedback: "太棒了，你已经亲手把新模块拼进了方案",
    body: "按住任意模块左上角的拖拽把手，拖到阶段之间可以新建串行阶段，拖入同一阶段可以并行执行，松手就能看到卡片落位。",
  },
  8: {
    target: "plan-settings-btn", title: "微调方案设置",
    feedback: "做得漂亮，不同阶段的串并行组合会直接改变最终分析效果",
    body: "点击「方案设置」，看看这次要搜索哪些词、采集哪些数据。",
  },
  9: {
    target: "header-tools", title: "认识「分析档案」和「工具箱」",
    feedback: "很好，你已经掌握了如何微调检索词与采集权限",
    body: "每次运行的完整结果都会独立保存在「分析档案」，删除方案后仍可查看。日常盯竞品、写文案，可以打开「工具箱」。",
  },
  10: {
    target: "run-plan-btn", title: "亲手运行方案",
    feedback: "只差最后一步，现在来亲手跑通整套方案",
    body: "点击「运行方案」，系统会调用已连接的采集源（MCP），按阶段拉取行情并产出分析结果。",
  },
  complete: {
    title: "恭喜你完成新手引导",
    body: "方案已启动，你可以留在画布上查看各阶段进度。以后想再练习，随时可以在「数据源与设置」底部重新开启新手引导。",
  },
};

interface Props {
  step: TourStep;
  menuOpen: boolean;
  settingsOpen: boolean;
  dragging: boolean;
  skipped: boolean;
  toolsOpen: boolean;
  connected: boolean;
  showingSources: boolean;
  seenSources: boolean;
  openedModuleMenu: boolean;
  triedDrag: boolean;
  onSources: () => void;
  onFill: () => void;
  onAttachSampleImage: (dataUrl: string) => boolean;
  onContinue: () => void;
  onBack: () => void;
  onExit: () => void;
}

const dim = "pointer-events-auto absolute bg-[rgba(22,22,20,0.48)]";
const primary = "rounded-lg border border-transparent bg-[#0F5C43] px-4 py-2 text-sm font-medium text-white enabled:hover:bg-[#0B4935] disabled:cursor-not-allowed disabled:border-[#E6E4DD] disabled:bg-[#EFEDE7] disabled:text-[#9C9A93]";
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

function drawSampleImage() {
  const canvas = document.createElement("canvas");
  canvas.width = 1040;
  canvas.height = 520;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  ctx.scale(2, 2);
  ctx.fillStyle = "#FAF9F4";
  ctx.fillRect(0, 0, 520, 260);
  ctx.fillStyle = "#0F5C43";
  ctx.fillRect(0, 0, 520, 6);
  const label = (text: string, x: number, y: number, size: number, color: string, weight = 400) => {
    ctx.font = `${weight} ${size}px "PingFang SC", "Microsoft YaHei", sans-serif`;
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
  };
  label("竞品动态记录", 24, 37, 17, "#0F5C43", 600);
  label("法式复古高腰连衣裙", 24, 78, 28, "#161614", 600);
  const rows = [
    ["主力平台", "抖音 / 天猫 / 小红书"],
    ["售价", "¥189（券后 ¥159）"],
    ["近 30 天销量", "抖音 6,840 件 / 天猫 4,120 件"],
    ["核心痛点", "浅色略透、腰头偏紧"],
  ];
  rows.forEach(([key, value], index) => {
    const y = 96 + index * 38;
    ctx.fillStyle = "#DADAD0";
    ctx.fillRect(24, y, 472, 1);
    label(key, 24, y + 26, 16, "#5C5B56");
    label(value, 158, y + 26, 19, "#161614", 500);
  });
  return canvas.toDataURL("image/png");
}

function SampleActions({ onFill, onAttachSampleImage }: Pick<Props, "onFill" | "onAttachSampleImage">) {
  const [dataUrl] = React.useState(drawSampleImage);
  const [status, setStatus] = React.useState<"idle" | "copied" | "attached" | "full">("idle");
  const [pending, setPending] = React.useState(false);
  const button = React.useRef<HTMLButtonElement>(null);

  async function copyImage() {
    setPending(true);
    try {
      const bytes = Uint8Array.from(atob(dataUrl.split(",")[1]), char => char.charCodeAt(0));
      const blob = new Blob([bytes], { type: "image/png" });
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      setStatus("copied");
    } catch {
      if (!button.current) return;
      setStatus(onAttachSampleImage(dataUrl) ? "attached" : "full");
    } finally {
      setPending(false);
    }
    if (button.current) document.querySelector<HTMLTextAreaElement>('[data-tour="composer-box"] textarea')?.focus();
  }

  return <div className="grid w-full gap-2">
    {dataUrl && <>
      <img src={dataUrl} alt="示例截图，法式复古高腰连衣裙竞品动态记录" className="w-full rounded-md border border-[#E6E4DD]" />
      <button ref={button} className={primary} disabled={pending} onClick={copyImage}>
        {status === "copied" ? "已复制，去输入框按 Ctrl+V 粘贴" : "复制示例图片"}
      </button>
      {(status === "attached" || status === "full") && <p role="status" className="text-xs leading-5 text-[#0F5C43]">
        {status === "attached" ? "当前环境不支持剪贴板写图，已直接为你附带示例截图" : "图片已满，请先移除一张再试"}
      </p>}
    </>}
    <button className={secondary} onClick={onFill}>一键填入示例文字</button>
  </div>;
}

export function OnboardingTour({
  step, menuOpen, settingsOpen, dragging, skipped, toolsOpen, connected, showingSources,
  seenSources, openedModuleMenu, triedDrag, onSources, onFill, onAttachSampleImage, onContinue, onBack, onExit,
}: Props) {
  const info = steps[step];
  const body = menuOpen ? "点选任意一个模块，试着把它拼到画布上。加入后，你就可以调整它的位置。"
    : settingsOpen ? "这里可以调整外部搜索的主词、勾选细分词、指定分析侧重，以及控制是否开启联网深度采集，帮你精准控费。"
    : step === 10 && !connected ? "当前未开启联网采集。点击「运行方案」，这次将仅使用本地数据，按阶段运行。"
    : info.body;
  const anchor = settingsOpen ? "plan-confirm-bar" : menuOpen ? "module-menu" : toolsOpen ? "tools-drawer" : "target" in info ? info.target : undefined;
  const card = React.useRef<HTMLElement>(null);
  const [layout, setLayout] = React.useState<{ rect?: DOMRect; style: React.CSSProperties }>();
  React.useLayoutEffect(() => {
    const panel = card.current;
    if (!panel) return;
    const findTarget = () => anchor ? document.querySelector<HTMLElement>(`[data-tour="${anchor}"]`) : null;
    let target = findTarget();
    const handles = '[data-tour="drag-handle"]';
    const firstHandle = () => step === 7 ? target?.querySelector<HTMLElement>(handles) : null;
    let frame = 0;
    function measure() {
      if (!panel) return;
      let rect = target?.getBoundingClientRect();
      if (rect && (rect.bottom <= 0 || rect.top >= window.innerHeight)) {
        target?.scrollIntoView({ block: "center", behavior: "instant" });
        rect = target?.getBoundingClientRect();
      }
      const style = placeCard(rect, panel.offsetWidth, panel.offsetHeight, step === 2 || step === 3 || toolsOpen);
      if (rect && (step === 7 || settingsOpen)) {
        if (rect.left >= panel.offsetWidth + 28) {
          style.top = Math.max(12, Math.min((firstHandle()?.getBoundingClientRect().top ?? rect.top) - 24,
            window.innerHeight - panel.offsetHeight - 12));
        } else {
          // 窄屏上长轨道和设置条可能高于视口，给引导卡留出可滚动的区域。
          style.top = undefined;
          style.bottom = 12;
          style.maxHeight = window.innerHeight * 0.38;
        }
      }
      setLayout({ rect, style });
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    }
    function guard(event: Event) {
      const node = event.target as Node;
      if (panel?.contains(node) || (target?.contains(node) && (step !== 7 || (node instanceof Element && node.closest(handles))))) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.type === "focusin") panel?.focus({ preventScroll: true });
    }
    function keyboard(event: KeyboardEvent) {
      if (event.key !== "Tab") return;
      const selector = step === 7 ? handles : "button:enabled, input:enabled, select:enabled, textarea:enabled, [tabindex='0']";
      const items = [...(target?.matches(selector) ? [target] : []),
        ...Array.from(target?.querySelectorAll<HTMLElement>(selector) ?? []),
        ...Array.from(panel?.querySelectorAll<HTMLElement>("button:enabled") ?? [])]
        .filter(item => item.getClientRects().length);
      const index = items.indexOf(document.activeElement as HTMLElement);
      event.preventDefault();
      items[(index + (event.shiftKey ? -1 : 1) + items.length) % items.length]?.focus();
    }
    const observer = new ResizeObserver(schedule);
    observer.observe(panel);
    function revealTarget() {
      (firstHandle() ?? target)?.scrollIntoView({ block: settingsOpen ? "start" : "center", inline: "nearest", behavior: "instant" });
      if (anchor === "apply-draft-btn") {
        const chat = target?.closest(".wb-scroll");
        if (chat) chat.scrollTop = chat.scrollHeight;
      }
      if (target) observer.observe(target);
      if (target?.parentElement) observer.observe(target.parentElement);
      measure();
    }
    panel.focus({ preventScroll: true });
    revealTarget();
    // 切换设置页签时，目标按钮可能在引导卡布局之后才挂载。
    const pending = anchor && !target ? new MutationObserver(() => {
      target = findTarget();
      if (!target) return;
      pending?.disconnect();
      revealTarget();
    }) : undefined;
    pending?.observe(document.body, { childList: true, subtree: true });
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    document.addEventListener("focusin", guard, true);
    document.addEventListener("click", guard, true);
    document.addEventListener("keydown", keyboard, true);
    return () => {
      cancelAnimationFrame(frame);
      pending?.disconnect();
      observer.disconnect();
      window.removeEventListener("resize", schedule);
      window.removeEventListener("scroll", schedule, true);
      document.removeEventListener("focusin", guard, true);
      document.removeEventListener("click", guard, true);
      document.removeEventListener("keydown", keyboard, true);
    };
  }, [anchor, step, settingsOpen]);

  const r = layout?.rect;
  const progress = typeof step === "number" ? step : step === "complete" ? 10 : 0;
  return <div hidden={dragging} className="pointer-events-none fixed inset-0 z-[100] overflow-hidden text-[#161614]">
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
        <span className="font-medium tabular-nums text-[#0F5C43]">新手引导{typeof step === "number" ? ` · 第 ${step} / 10 步` : step === "complete" ? " · 已完成" : ""}</span>
        <button type="button" onClick={onExit} className="py-1 text-[#5C5B56] hover:text-[#161614]">退出引导</button>
      </div>
      {!skipped && "feedback" in info && <p className="rounded-md bg-[#F8F7F4] px-3 py-2 text-xs leading-5 text-[#0F5C43]">{info.feedback}</p>}
      <div className="space-y-2">
        <h2 id="tour-title" className="text-lg font-semibold leading-7">{info.title}</h2>
        <p className="text-[#5C5B56]">{body}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {step === "welcome" && <>
          <button className={primary} onClick={onContinue}>开始新手引导</button>
          <button className={secondary} onClick={onExit}>暂不需要</button>
        </>}
        {step === 3 && <>
          <button className={seenSources ? secondary : primary} onClick={onSources}>{showingSources ? "查看模型与 API" : "查看采集源（MCP）"}</button>
          <button className={primary} disabled={!seenSources} onClick={onContinue}>都清楚了，进入工作台</button>
        </>}
        {step === 4 && <SampleActions onFill={onFill} onAttachSampleImage={onAttachSampleImage} />}
        {step === 6 && <button className={primary} disabled={!openedModuleMenu} onClick={onContinue}>我已了解，继续下一步</button>}
        {step === 7 && <button className={primary} disabled={!triedDrag} onClick={onContinue}>我已了解移动方式，继续下一步</button>}
        {step === 8 && <button className={primary} disabled={!settingsOpen} onClick={onContinue}>设置清楚了，继续下一步</button>}
        {step === 9 && <button className={primary} onClick={onContinue}>明白了，准备运行方案</button>}
        {step === "complete" && <button className={primary} onClick={onExit}>留在当前方案继续查看</button>}
        {typeof step === "number" && ![3, 4, 6, 7, 8, 9].includes(step) && <p className="flex w-full items-center gap-2 text-xs leading-5 text-[#5C5B56]">
          <LockKeyhole size={16} aria-hidden />请完成高亮处操作以继续
        </p>}
      </div>
      <div className="flex items-center gap-3">
        {typeof step === "number" && !dragging && (
          <button type="button" onClick={onBack} className="rounded px-2 py-1 text-xs leading-6 text-[#5C5B56] hover:bg-[#F8F7F4] hover:text-[#161614]">上一步</button>
        )}
        <div className="h-1 flex-1 overflow-hidden rounded-full bg-[#E6E4DD]">
          <div className="h-full bg-[#0F5C43]" style={{ width: `${progress / 10 * 100}%` }} />
        </div>
      </div>
    </section>
  </div>;
}
