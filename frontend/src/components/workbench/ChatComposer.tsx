import * as React from "react";
import { ImagePlus, Mic, Send, Square, X } from "lucide-react";

export const MAX_IMAGES = 3;
const MAX_IMAGE_EDGE = 1600;
const MAX_RECORD_SECONDS = 60;
const demoVoiceNote = "语音转写暂不可用，已填入示例文字";

interface ChatComposerProps {
  imageState?: [string[], React.Dispatch<React.SetStateAction<string[]>>];
  value: string;
  onChange: (next: string) => void;
  disabled: boolean;
  sendingDisabled: boolean;
  onSubmit: (text: string, images: string[]) => void;
  onTranscribe: (audio: Blob, filename: string) => Promise<{ text: string; model: string }>;
}

function formatDuration(seconds: number) {
  const mins = String(Math.floor(seconds / 60)).padStart(2, "0");
  const secs = String(seconds % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}

function readAsDataUrl(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("图片读取失败"));
    reader.readAsDataURL(file);
  });
}

async function compressImageFile(file: File): Promise<string> {
  if (!/^image\/(png|jpeg|jpg|webp|gif)$/i.test(file.type)) {
    throw new Error("仅支持 PNG、JPG、WebP 或 GIF 图片");
  }
  const rawUrl = await readAsDataUrl(file);
  if (file.type === "image/gif" && file.size <= 3 * 1024 * 1024) {
    return rawUrl;
  }
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const maxDim = Math.max(img.width, img.height);
      const scale = maxDim > MAX_IMAGE_EDGE ? MAX_IMAGE_EDGE / maxDim : 1;
      const width = Math.max(1, Math.round(img.width * scale));
      const height = Math.max(1, Math.round(img.height * scale));
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        resolve(rawUrl);
        return;
      }
      ctx.drawImage(img, 0, 0, width, height);
      const outputMime = file.type === "image/png" && file.size <= 900 * 1024 ? "image/png" : "image/jpeg";
      resolve(canvas.toDataURL(outputMime, 0.85));
    };
    img.onerror = () => reject(new Error("图片解析失败，请重新截图"));
    img.src = rawUrl;
  });
}

function pickAudioMimeType(): { mimeType: string; ext: string } {
  if (typeof MediaRecorder === "undefined") return { mimeType: "", ext: "webm" };
  const candidates = [
    { mimeType: "audio/webm;codecs=opus", ext: "webm" },
    { mimeType: "audio/webm", ext: "webm" },
    { mimeType: "audio/mp4", ext: "m4a" },
    { mimeType: "audio/ogg;codecs=opus", ext: "ogg" },
  ];
  for (const item of candidates) {
    if (MediaRecorder.isTypeSupported(item.mimeType)) return item;
  }
  return { mimeType: "", ext: "webm" };
}

export function ChatComposer({
  value,
  onChange,
  disabled,
  sendingDisabled,
  onSubmit,
  onTranscribe,
  imageState,
}: ChatComposerProps) {
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const recorderRef = React.useRef<MediaRecorder | null>(null);
  const streamRef = React.useRef<MediaStream | null>(null);
  const chunksRef = React.useRef<Blob[]>([]);
  const timerRef = React.useRef<number | null>(null);
  const cancelledRef = React.useRef(false);
  const valueRef = React.useRef(value);
  valueRef.current = value;

  const localImages = React.useState<string[]>([]);
  const [images, setImages] = imageState ?? localImages;
  const [dragging, setDragging] = React.useState(false);
  const [recording, setRecording] = React.useState(false);
  const [transcribing, setTranscribing] = React.useState(false);
  const [recordSeconds, setRecordSeconds] = React.useState(0);
  const [statusNote, setStatusNote] = React.useState("");

  const resizeTextarea = React.useCallback((el?: HTMLTextAreaElement | null) => {
    const node = el ?? textareaRef.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 160)}px`;
  }, []);

  React.useEffect(() => {
    resizeTextarea();
  }, [value, resizeTextarea]);

  const cleanupMedia = React.useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop());
      streamRef.current = null;
    }
    recorderRef.current = null;
  }, []);

  React.useEffect(() => cleanupMedia, [cleanupMedia]);

  const addFiles = React.useCallback(async (fileList: File[]) => {
    const picked = fileList.filter(f => f.type.startsWith("image/"));
    if (!picked.length) return;
    setStatusNote("");
    const remaining = MAX_IMAGES - images.length;
    if (remaining <= 0) {
      setStatusNote(`单次最多附带 ${MAX_IMAGES} 张截图`);
      return;
    }
    const toProcess = picked.slice(0, remaining);
    if (picked.length > remaining) {
      setStatusNote(`单次最多附带 ${MAX_IMAGES} 张截图，已保留前 ${remaining} 张`);
    }
    const nextUrls: string[] = [];
    for (const file of toProcess) {
      try {
        nextUrls.push(await compressImageFile(file));
      } catch (err) {
        setStatusNote(err instanceof Error ? err.message : "图片处理失败，请重试");
      }
    }
    if (nextUrls.length) {
      setImages(prev => [...prev, ...nextUrls].slice(0, MAX_IMAGES));
    }
  }, [images.length, setImages]);

  const stopRecording = React.useCallback((cancel = false) => {
    cancelledRef.current = cancel;
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    } else {
      cleanupMedia();
      setRecording(false);
      setRecordSeconds(0);
    }
  }, [cleanupMedia]);

  const startRecording = async () => {
    if (disabled || transcribing || recording) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setStatusNote("当前环境不支持麦克风录音，请检查系统权限");
      return;
    }
    setStatusNote("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const { mimeType, ext } = pickAudioMimeType();
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      streamRef.current = stream;
      recorderRef.current = recorder;
      chunksRef.current = [];
      cancelledRef.current = false;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = async () => {
        const wasCancelled = cancelledRef.current;
        const blobType = recorder.mimeType || mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: blobType });
        chunksRef.current = [];
        cleanupMedia();
        setRecording(false);
        setRecordSeconds(0);
        if (wasCancelled) {
          setStatusNote("已取消本次录音");
          return;
        }
        if (blob.size < 400) {
          setStatusNote("录音时间太短，请按住说话后再试");
          return;
        }
        setTranscribing(true);
        setStatusNote("正在识别语音……");
        try {
          const result = await onTranscribe(blob, `voice.${ext}`);
          const spoken = (result.text || "").trim();
          if (!spoken) {
            setStatusNote("未识别到清晰语音，请靠近麦克风重试");
          } else {
            const existing = valueRef.current.trim();
            const merged = existing ? `${existing} ${spoken}` : spoken;
            onChange(merged);
            setStatusNote(result.model === "demo" ? demoVoiceNote : "");
            window.requestAnimationFrame(() => {
              const el = textareaRef.current;
              if (el) {
                el.focus();
                el.setSelectionRange(merged.length, merged.length);
                resizeTextarea(el);
              }
            });
          }
        } catch (err) {
          const msg = err instanceof Error && /[一-龥]/.test(err.message)
            ? err.message
            : "语音识别失败，请检查「数据源与设置 → 模型与 API」中的语音识别配置";
          setStatusNote(msg);
        } finally {
          setTranscribing(false);
        }
      };

      recorder.start(250);
      setRecording(true);
      setRecordSeconds(0);
      timerRef.current = window.setInterval(() => {
        setRecordSeconds(prev => {
          if (prev + 1 >= MAX_RECORD_SECONDS) {
            stopRecording(false);
            return MAX_RECORD_SECONDS;
          }
          return prev + 1;
        });
      }, 1000);
    } catch {
      cleanupMedia();
      setStatusNote("无法访问麦克风，请允许麦克风权限后重试");
    }
  };

  const canSend = !sendingDisabled && !recording && !transcribing && (Boolean(value.trim()) || images.length > 0);

  const triggerSubmit = () => {
    if (!canSend) return;
    const text = value.trim();
    const attached = images;
    setImages([]);
    setStatusNote("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    onSubmit(text, attached);
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        triggerSubmit();
      }}
      onDragOver={(e) => {
        if (disabled) return;
        if (Array.from(e.dataTransfer.types).includes("Files")) {
          e.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        setDragging(false);
        if (disabled) return;
        const files = Array.from(e.dataTransfer.files || []);
        if (files.some(f => f.type.startsWith("image/"))) {
          e.preventDefault();
          void addFiles(files);
        }
      }}
      className={`rounded-xl border bg-[#FFFFFF] shadow-[0_2px_8px_rgba(22,22,20,0.04)] transition-[border-color,box-shadow] focus-within:border-[#161614] focus-within:shadow-[0_6px_20px_rgba(22,22,20,0.08)] motion-reduce:transition-none ${
        dragging ? "border-dashed border-[#0F5C43] bg-[#F8FAF9]" : "border-[#DFDDD6]"
      }`}
    >
      <input
        ref={fileInputRef}
        type="file"
        hidden
        multiple
        accept="image/png,image/jpeg,image/webp,image/gif"
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = "";
          void addFiles(files);
        }}
      />

      {images.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-[#F1EFEA] px-3 pt-2.5 pb-2">
          {images.map((src, idx) => (
            <div key={idx} className="group relative size-14 overflow-hidden rounded-lg border border-[#E6E4DD] bg-[#F8F7F4]">
              <img src={src} alt={`待发送截图 ${idx + 1}`} className="size-full object-cover" />
              <button
                type="button"
                aria-label={`移除第 ${idx + 1} 张图片`}
                onClick={() => setImages(prev => prev.filter((_, i) => i !== idx))}
                className="absolute right-0.5 top-0.5 inline-flex size-4 items-center justify-center rounded-full bg-[#161614]/80 text-white hover:bg-[#161614]"
              >
                <X className="size-2.5" strokeWidth={2} />
              </button>
            </div>
          ))}
          <span className="ml-auto text-[11px] text-[#8A8882] tabular-nums">
            已附带 {images.length}/{MAX_IMAGES} 张
          </span>
        </div>
      )}

      {recording && (
        <div className="flex items-center justify-between gap-2 border-b border-[#F1EFEA] bg-[#FAF9F6] px-3.5 py-2 text-xs">
          <div className="flex items-center gap-2 text-[#161614]">
            <span className="size-2 rounded-full bg-[#B83B2A]" />
            <span>正在录音</span>
            <span className="font-medium text-[#5C5B56] tabular-nums">{formatDuration(recordSeconds)}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => stopRecording(true)}
              className="px-2 py-1 text-[#5C5B56] hover:text-[#161614]"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => stopRecording(false)}
              className="inline-flex items-center gap-1 rounded bg-[#161614] px-2.5 py-1 text-white hover:bg-[#2A2A27]"
            >
              <Square className="size-2.5 fill-current" />完成转写
            </button>
          </div>
        </div>
      )}

      <textarea
        ref={textareaRef}
        rows={1}
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          resizeTextarea(e.currentTarget);
        }}
        onPaste={(e) => {
          if (disabled) return;
          const items = Array.from(e.clipboardData?.items || []);
          const files = items
            .filter(item => item.type.startsWith("image/"))
            .map(item => item.getAsFile())
            .filter((file): file is File => Boolean(file));
          if (files.length > 0) {
            e.preventDefault();
            void addFiles(files);
          }
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            triggerSubmit();
          }
        }}
        disabled={disabled || recording || transcribing}
        placeholder={
          dragging
            ? "松开即可添加截图"
            : "提问、粘贴截图，或点麦克风口述需求（Shift+Enter 换行）"
        }
        className="wb-scroll block max-h-40 w-full resize-none bg-transparent px-3.5 pt-3 pb-2.5 text-[13px] leading-relaxed text-[#161614] placeholder:text-[#8A8882] outline-none"
      />

      <div className="flex items-center justify-between gap-2 border-t border-[#F1EFEA] px-3 py-2">
        <span className={`truncate text-[11px] ${statusNote && !transcribing && statusNote !== demoVoiceNote ? "text-[#B83B2A]" : "text-[#8A8882]"}`}>
          {statusNote || "支持 Ctrl+V 粘贴截图与语音转文字，改方案前会先出草案"}
        </span>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            disabled={disabled || recording || transcribing || images.length >= MAX_IMAGES}
            onClick={() => fileInputRef.current?.click()}
            title="上传截图（支持 Ctrl+V 粘贴）"
            aria-label="上传截图"
            className="inline-flex size-7 items-center justify-center rounded-lg text-[#5C5B56] transition-colors hover:bg-[#F2F0EB] hover:text-[#161614] disabled:opacity-40"
          >
            <ImagePlus className="size-3.5" strokeWidth={1.75} />
          </button>
          <button
            type="button"
            disabled={disabled || transcribing}
            onClick={() => (recording ? stopRecording(false) : void startRecording())}
            title={recording ? "停止并转写语音" : "语音输入"}
            aria-label={recording ? "停止并转写语音" : "语音输入"}
            className={`inline-flex size-7 items-center justify-center rounded-lg transition-colors disabled:opacity-40 ${
              recording
                ? "bg-[#B83B2A] text-white hover:bg-[#973323]"
                : "text-[#5C5B56] hover:bg-[#F2F0EB] hover:text-[#161614]"
            }`}
          >
            {recording ? <Square className="size-3 fill-current" /> : <Mic className="size-3.5" strokeWidth={1.75} />}
          </button>
          <button
            type="submit"
            disabled={!canSend}
            className={`inline-flex size-7 shrink-0 items-center justify-center rounded-lg transition-colors active:scale-[0.96] motion-reduce:transition-none ${
              canSend
                ? "bg-[#161614] text-white hover:bg-[#2A2A27]"
                : "bg-[#F4F3EE] text-[#9C9A93]"
            }`}
            title="发送"
            aria-label="发送"
          >
            <Send className="size-3.5" strokeWidth={1.75} />
          </button>
        </div>
      </div>
    </form>
  );
}
