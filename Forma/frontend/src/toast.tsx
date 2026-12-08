import { createContext, ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "./ui";

type Tone = "success" | "error";
type Notify = (message: string, tone?: Tone) => void;
const ToastContext = createContext<Notify>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ message: string; tone: Tone; id: number }>();
  const popup = useRef<HTMLDivElement>(null);
  const sequence = useRef(0);
  const notify = useCallback<Notify>((message, tone = "error") => {
    setToast({ message, tone, id: ++sequence.current });
  }, []);

  useLayoutEffect(() => {
    if (toast) popup.current?.showPopover?.();
  }, [toast]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(
      () => setToast(undefined),
      toast.tone === "error" ? 6000 : 3500,
    );
    return () => window.clearTimeout(timer);
  }, [toast]);

  return (
    <ToastContext.Provider value={notify}>
      {children}
      {toast && (
        <div className={"toast toast-" + toast.tone} key={toast.id} popover="manual" ref={popup}>
          <Icon name={toast.tone === "error" ? "warning" : "check"} />
          <span role={toast.tone === "error" ? "alert" : "status"}>{toast.message}</span>
          <button type="button" aria-label="Закрыть уведомление" onClick={() => setToast(undefined)}>
            <Icon name="x" size={18} />
          </button>
        </div>
      )}
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
