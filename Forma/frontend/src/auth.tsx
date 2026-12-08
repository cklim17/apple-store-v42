import { FormEvent, ReactNode, useEffect, useState } from "react";
import { api, identity, User } from "./api";
import { Field, Run, useFormErrors } from "./ui";
import { useToast } from "./toast";

type Options = { yandex: boolean; mailbox: string | null };
type MagicRequestResult = { ok: boolean; debug_link?: string };

const yandexSignInLabel = (
  <>
    <img src="/yandex-icon.png" alt="" width={18} height={18} />
    Войти через Яндекс
  </>
);

function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <section className="authLayout">
      <div className="authBrand" aria-hidden="true">
        <span className="brandMark" />
      </div>
      <div className="authPanel">{children}</div>
    </section>
  );
}

export function Login({ run, next }: { run: Run; next: string }) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [options, setOptions] = useState<Options>();
  const notify = useToast();
  const feedback = useFormErrors();
  useEffect(() => {
    const url = new URL(location.href);
    if (url.searchParams.get("signin") === "yandex") {
      notify("Вход через Яндекс не завершился. Попробуйте ещё раз.");
      url.searchParams.delete("signin");
      history.replaceState(history.state, "", url);
    }
  }, [notify]);
  useEffect(() => {
    const controller = new AbortController();
    api<Options>(identity + "/auth/options", "GET", undefined, controller.signal)
      .then(setOptions)
      .catch(() => {
        if (!controller.signal.aborted) setOptions({ yandex: false, mailbox: null });
      });
    return () => controller.abort();
  }, []);

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    feedback.clear();
    run(async () => {
      try {
        const { debug_link } = await api<MagicRequestResult>(
          identity + "/magic/request",
          "POST",
          { email, next },
        );
        if (debug_link) console.log("[Forma] Ссылка для входа:", debug_link);
        setSent(true);
      } catch (error) {
        if (!feedback.apply(error, ["email"])) throw error;
        notify("Проверьте адрес электронной почты.");
      }
    });
  }

  return (
    <AuthLayout>
      <h1>{sent ? "Проверьте почту" : "Войти в Forma"}</h1>
      {sent ? (
        <div className="authActions">
          <p role="status">Ссылка отправлена на <b>{email.trim()}</b>. Она действует 15 минут.</p>
          {options?.mailbox && (
            <a className="primary" href={options.mailbox} target="_blank" rel="noreferrer">
              Открыть тестовую почту
            </a>
          )}
          <button className="textBtn" onClick={() => setSent(false)}>
            Изменить email
          </button>
        </div>
      ) : (
        <>
          <p>Войдите по одноразовой ссылке из письма или через Яндекс ID.</p>
          <form onSubmit={submit} onInvalid={feedback.onInvalid} onInput={feedback.onInput}>
            <Field
              label="Email"
              name="email"
              error={feedback.errors.email}
              type="email"
              autoComplete="email"
              placeholder="name@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              maxLength={254}
            />
            <button type="submit" className="primary">Войти</button>
          </form>
          <div className="authAlternative">
            {options?.yandex ? (
              <a className="secondary" href={identity + "/yandex/start?next=" + encodeURIComponent(next)}>
                {yandexSignInLabel}
              </a>
            ) : (
              <button className="secondary" disabled>{yandexSignInLabel}</button>
            )}
          </div>
        </>
      )}
    </AuthLayout>
  );
}

export function MagicConfirm({
  token,
  run,
  onLogin,
}: {
  token: string;
  run: Run;
  onLogin: (user: User, next: string) => void;
}) {
  function complete(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    run(async () => {
      const { next } = await api<{ next: string }>(identity + "/magic/verify", "POST", { token });
      onLogin(await api<User>(identity + "/session"), next);
    });
  }

  return (
    <AuthLayout>
      <h1>Подтвердите вход</h1>
      <p>Ссылка откроет ваш аккаунт Forma в этом браузере.</p>
      <form onSubmit={complete}>
        <button className="primary">Войти в Forma</button>
      </form>
      <a className="textBtn" href="#login">Запросить новую ссылку</a>
    </AuthLayout>
  );
}
