import { useEffect, useRef, useState } from "react";
import { PickupPoint } from "./api";
import { useToast } from "./toast";
import { Icon } from "./ui";

function isPickupPoint(value: unknown): value is PickupPoint {
  if (!value || typeof value !== "object") return false;
  const { id, city, full_address } = value as Partial<PickupPoint>;
  return (
    typeof id === "string" &&
    /^[a-zA-Z0-9._:-]{1,160}$/.test(id) &&
    typeof city === "string" &&
    city.trim().length > 0 &&
    city.length <= 150 &&
    typeof full_address === "string" &&
    full_address.trim().length > 0 &&
    full_address.length <= 500
  );
}

export function PickupDialog({
  city,
  onClose,
  onSelect,
}: {
  city: string;
  onClose: () => void;
  onSelect: (point: PickupPoint) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const notify = useToast();
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  useEffect(() => {
    if (status === "error") notify("Карта пунктов выдачи не загрузилась.");
  }, [status, notify]);

  useEffect(() => {
    const timer = window.setTimeout(() => setStatus("error"), 15000);
    function message(event: MessageEvent) {
      if (
        event.source !== frame.current?.contentWindow ||
        event.origin !== "null" ||
        event.data?.source !== "forma-pickup"
      ) {
        return;
      }
      if (event.data.type === "ready" || event.data.type === "error") {
        window.clearTimeout(timer);
        setStatus(event.data.type);
      }
      if (event.data.type === "selected" && isPickupPoint(event.data.point)) {
        onSelect(event.data.point);
        dialog.current?.close();
      }
    }
    window.addEventListener("message", message);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("message", message);
    };
  }, [attempt, onSelect]);

  return (
    <dialog
      className="pickupDialog"
      aria-labelledby="pickup-title"
      ref={dialog}
      onClose={onClose}
    >
      <div className="pickupHeader">
        <button className="back" type="button" autoFocus onClick={() => dialog.current?.close()}>
          <Icon name="back" size={18} /> Назад
        </button>
        <h2 id="pickup-title">Пункт выдачи Яндекс Маркета</h2>
      </div>
      {status === "loading" && <p role="status">Загружаем карту…</p>}
      {status === "error" && (
        <div className="actions">
          <button
            type="button"
            onClick={() => {
              setStatus("loading");
              setAttempt(attempt + 1);
            }}
          >
            Повторить
          </button>
        </div>
      )}
      <iframe
        className="pickupMap"
        ref={frame}
        key={attempt}
        title="Карта пунктов выдачи"
        sandbox="allow-scripts"
        src={"/pickup-widget.html#" + new URLSearchParams({ city })}
        hidden={status === "error"}
      />
    </dialog>
  );
}
