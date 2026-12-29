import * as React from "react";
import * as Dialog from "@radix-ui/react-dialog";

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
  const pending = React.useRef<((accepted: boolean) => void) | null>(null);
  const trigger = React.useRef<HTMLElement | null>(null);

  const confirm = React.useCallback<Confirm>(request => new Promise<boolean>(resolve => {
    if (pending.current) return resolve(false);
    trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    pending.current = resolve;
    setOptions(request);
  }), []);

  React.useEffect(() => () => pending.current?.(false), []);

  function finish(accepted: boolean) {
    pending.current?.(accepted);
    pending.current = null;
    setOptions(undefined);
  }

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Dialog.Root open={!!options} onOpenChange={open => { if (!open) finish(false); }}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-[#161614]/20" />
          <Dialog.Content
            {...(options?.description ? {} : { "aria-describedby": undefined })}
            onCloseAutoFocus={event => {
              event.preventDefault();
              trigger.current?.focus({ preventScroll: true });
            }}
            className="fixed left-1/2 top-1/2 z-50 max-h-[90dvh] w-[calc(100vw-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-[#E6E4DD] bg-[#FFFFFF] p-5 text-[#161614] shadow-[0_16px_40px_rgba(22,22,20,0.12)]"
          >
            <Dialog.Title className="break-words text-base font-semibold leading-relaxed">{options?.title}</Dialog.Title>
            {options?.description && (
              <Dialog.Description className="mt-2 break-words text-sm leading-relaxed text-[#5C5B56]">
                {options.description}
              </Dialog.Description>
            )}
            <div className="mt-5 flex justify-end gap-2 text-sm font-medium">
              <Dialog.Close type="button" className="rounded-lg border border-[#E6E4DD] px-4 py-2 text-[#5C5B56] hover:bg-[#FAF9F6]">
                取消
              </Dialog.Close>
              <button type="button" onClick={() => finish(true)}
                className="rounded-lg bg-[#B83B2A] px-4 py-2 text-white hover:bg-[#9F3325]">
                {options?.confirmLabel ?? "确认删除"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </ConfirmContext.Provider>
  );
}
