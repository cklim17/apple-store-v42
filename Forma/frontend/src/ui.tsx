import React, { useEffect, useId, useState } from "react";
import { ApiError } from "./api";
export type Run = (work: () => Promise<void>) => void;
export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  const paths: Record<string, React.ReactNode> = {
    bag: (
      <>
        <path d="M5 8h14l1 13H4L5 8Z" />
        <path d="M9 10V6a3 3 0 0 1 6 0v4" />
      </>
    ),
    catalog: (
      <>
        <rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.35" />
        <rect x="14" y="3.5" width="6.5" height="6.5" rx="1.35" />
        <rect x="3.5" y="14" width="6.5" height="6.5" rx="1.35" />
        <rect x="14" y="14" width="6.5" height="6.5" rx="1.35" />
      </>
    ),
    orders: (
      <>
        <rect x="5" y="3.5" width="14" height="17" rx="2.5" />
        <path d="M8.5 8.5h7m-7 3.5h7m-7 3.5H13" />
      </>
    ),
    user: (
      <>
        <circle cx="12" cy="8" r="3.5" />
        <path d="M4.5 21a7.5 7.5 0 0 1 15 0" />
      </>
    ),
    search: (
      <>
        <circle cx="10.5" cy="10.5" r="6.5" />
        <path d="m16 16 5 5" />
      </>
    ),
    plus: <path d="M12 5v14M5 12h14" />,
    image: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="3" />
        <circle cx="9" cy="9" r="1.5" />
        <path d="m4 17 4-4 3 3 4-5 5 5" />
      </>
    ),
    check: <path d="m5 12 4 4L19 6" />,
    back: <path d="M19 12H5m7-7-7 7 7 7" />,
    arrow: <path d="M5 12h14m-7-7 7 7-7 7" />,
    home: <path d="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z" />,
    warning: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5.5m0 4h.01" />
      </>
    ),
    chevron: <path d="m6 9 6 6 6-6" />,
    pin: (
      <>
        <path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z" />
        <circle cx="12" cy="10" r="2.5" />
      </>
    ),
    minus: <path d="M5 12h14" />,
    x: <path d="m6 6 12 12M18 6 6 18" />,
    filter: (
      <>
        <path d="M3 7h8m4 0h6M3 17h3m4 0h11" />
        <circle cx="13" cy="7" r="2" />
        <circle cx="8" cy="17" r="2" />
      </>
    ),
  };
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className="selectControl">
      <select {...props} />
      <Icon name="chevron" size={16} />
    </span>
  );
}
export function Picture({
  src,
  name,
  loading,
}: {
  src?: string;
  name: string;
  loading?: "eager" | "lazy";
}) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return src && !failed ? (
    <img src={src} alt={name} loading={loading} onError={() => setFailed(true)} />
  ) : (
    <div className="fallback" aria-label="Изображение отсутствует">
      {name}
    </div>
  );
}
export function Field({
  label,
  error,
  ...props
}: {
  label: string;
  error?: string;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  const generatedId = useId();
  const inputId = props.id ?? generatedId;
  const errorId = inputId + "-error";
  return (
    <div className="field">
      <label htmlFor={inputId}>{label}</label>
      <input
        {...props}
        id={inputId}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
      />
      {error && (
        <span className="fieldError" id={errorId}>
          {error}
        </span>
      )}
    </div>
  );
}

export function useFormErrors() {
  const [errors, setErrors] = useState<Record<string, string>>({});
  return {
    errors,
    clear: () => setErrors({}),
    onInvalid: (e: React.FormEvent<HTMLFormElement>) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      const { name, validity, validationMessage } = e.target;
      setErrors((previous) => ({
        ...previous,
        [name]: validity.valueMissing ? "Заполните это поле" : validationMessage,
      }));
    },
    onInput: (e: React.FormEvent<HTMLFormElement>) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      const { name } = e.target;
      setErrors((previous) =>
        previous[name] ? { ...previous, [name]: "" } : previous,
      );
    },
    apply(error: unknown, fields: string[]) {
      if (!(error instanceof ApiError)) return false;
      const matching = Object.entries(error.fields).flatMap(([path, message]) => {
        const name = path.replace(/^address\.(?:(?:courier|pickup)\.)?/, "");
        return fields.includes(name) ? [[name, message]] : [];
      });
      if (!matching.length) return false;
      setErrors((previous) => ({ ...previous, ...Object.fromEntries(matching) }));
      return true;
    },
  };
}
export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function EmptyShopPage({ icon, title }: { icon: "bag" | "orders"; title: string }) {
  return (
    <div className="shopEmpty">
      <div className="shopEmptyIcon"><Icon name={icon} size={53} /></div>
      <h2>{title}</h2>
      <a className="primary" href="#catalog">Перейти в каталог</a>
    </div>
  );
}
