import * as React from "react";
import * as Dialog from "@radix-ui/react-dialog";

import { Trash2, X } from "lucide-react";

type Options = {
  title: string;
  description?: string;
  confirmLabel?: "确认删除" | "确认清空";
};

type Confirm = (options: Options) => Promise<boolean>;
const ConfirmContext = React.createContext<Confirm | null>(null);

export function useConfirm() {
  const confirm = React.useContext(ConfirmContext);
  if (!confirm) throw new Error("确认操作需要在确认对话框组件内使用");
  return confirm;
}

export function ConfirmDialog({ children }: { children: React.ReactNode }) {
  const [options, setOptions] = React.useState<Options>();
  const [open, setOpen] = React.useState(false);
  const pending = React.useRef<((accepted: boolean) => void) | null>(null);
  const trigger = React.useRef<HTMLElement | null>(null);

  const confirm = React.useCallback<Confirm>(request => new Promise<boolean>(resolve => {
    if (pending.current) return resolve(false);
    trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    pending.current = resolve;
    setOptions(request);
    setOpen(true);
  }), []);

  React.useEffect(() => () => pending.current?.(false), []);

  function finish(accepted: boolean) {
    pending.current?.(accepted);
    pending.current = null;
    // 退出动画期间保留标题、说明和按钮文案。
    setOpen(false);
  }

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Dialog.Root open={open} onOpenChange={open => { if (!open) finish(false); }}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-[#161614]/28 backdrop-blur-[2px] wb-dialog-overlay" />
          <Dialog.Content
            {...(options?.description ? {} : { "aria-describedby": undefined })}
            onCloseAutoFocus={event => {
              event.preventDefault();
              trigger.current?.focus({ preventScroll: true });
            }}
            className="wb-dialog-panel fixed left-1/2 top-1/2 z-50 flex max-h-[90dvh] w-[calc(100vw-2rem)] max-w-[400px] flex-col overflow-hidden rounded-xl border border-[#DDDAD2] bg-[#FFFFFF] text-[#161614] shadow-[0_20px_48px_rgba(22,22,20,0.16),0_2px_8px_rgba(22,22,20,0.06)]"
          >
            <div aria-hidden="true" className="h-0.5 w-full shrink-0 bg-[#B83B2A]" />
            <div className="relative overflow-y-auto px-6 pt-5 pb-5">
              <Dialog.Close type="button" aria-label="关闭"
                className="absolute right-3 top-3 rounded-md p-1.5 text-[#8A8882] transition-colors hover:bg-[#F4F3EE] hover:text-[#161614]">
                <X className="size-4" />
              </Dialog.Close>
              <div className="flex items-start gap-3.5 pr-6">
                <div aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-[#EFE2DF] bg-[#FDF6F4] text-[#B83B2A]">
                  <Trash2 className="size-4" strokeWidth={1.7} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] font-medium text-[#8A8882]">
                    {options?.confirmLabel === "确认清空" ? "清空确认" : "删除确认"}
                  </div>
                  <Dialog.Title className="mt-1 break-words text-[15px] font-semibold leading-snug text-[#161614]">
                    {options?.title}
                  </Dialog.Title>
                  {options?.description && (
                    <Dialog.Description className="mt-2 break-words text-[13px] leading-relaxed text-[#5C5B56]">
                      {options.description}
                    </Dialog.Description>
                  )}
                </div>
              </div>
            </div>
            <div className="flex shrink-0 items-center justify-between gap-3 border-t border-[#ECEAE3] bg-[#FAF9F6] px-6 py-3.5">
              <span className="hidden items-center gap-1.5 text-[11px] text-[#8A8882] sm:inline-flex">
                <kbd className="rounded border border-[#DFDDD6] bg-white px-1.5 py-0.5 font-mono text-[10px] text-[#5C5B56]">Esc</kbd>
                <span>取消</span>
              </span>
              <div className="ml-auto flex items-center gap-2 text-[13px] font-medium">
                <Dialog.Close type="button"
                  className="rounded-lg border border-[#DCD9D0] bg-white px-3.5 py-1.5 text-[#3E3D39] transition-colors hover:border-[#C5C1B6] hover:text-[#161614] active:scale-[0.98]">
                  取消
                </Dialog.Close>
                <button type="button" onClick={() => finish(true)}
                  className="rounded-lg bg-[#B83B2A] px-3.5 py-1.5 text-white shadow-[0_1px_2px_rgba(184,59,42,0.24)] transition-colors hover:bg-[#9E3122] active:scale-[0.98]">
                  {options?.confirmLabel ?? "确认删除"}
                </button>
              </div>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </ConfirmContext.Provider>
  );
}
