import { LanguageToggle } from "./i18n/Language";
import { useLocale } from "./i18n/locale";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "./api";
import { auth, HandlerContext, type SessionHandler } from "./auth";

export function SignIn({ children }: { readonly children: ReactNode }) {
  const { t, text } = useLocale();
  const [handler, setHandler] = useState<SessionHandler>();
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!auth) return;
    let revision = 0;
    const { data } = auth.onAuthStateChange((_event, session) => {
      const current = ++revision;
      if (!session) {
        setHandler(undefined);
        setReady(true);
        return;
      }
      void api<SessionHandler>("session", {
        headers: { Authorization: `Bearer ${session.access_token}` },
      })
        .then((value) => {
          if (revision === current) setHandler(value);
        })
        .catch((problem: unknown) => {
          if (revision === current) {
            setHandler(undefined);
            setError(
              problem instanceof Error ? problem.message : "Sign-in failed.",
            );
          }
        })
        .finally(() => {
          if (revision === current) setReady(true);
        });
    });
    return () => {
      ++revision;
      data.subscription.unsubscribe();
    };
  }, []);
  if (handler) {
    return (
      <HandlerContext.Provider value={handler}>
        {children}
      </HandlerContext.Provider>
    );
  }
  if (auth && !ready)
    return <main role="status">{t("Checking your session…")}</main>;
  return (
    <main className="signin">
      <div className="signin-language">
        <LanguageToggle />
      </div>
      <form
        className="panel"
        onSubmit={(event) => {
          event.preventDefault();
          if (!auth) return;
          const form = new FormData(event.currentTarget);
          setBusy(true);
          setError("");
          void auth
            .signInWithPassword({
              email: form.get("email") as string,
              password: form.get("password") as string,
            })
            .then(({ error }) => {
              if (error) setError(error.message);
            })
            .catch(() => {
              setError("Sign-in is unavailable. Try again.");
            })
            .finally(() => {
              setBusy(false);
            });
        }}
      >
        <h1>{t("UnderCover sign-in")}</h1>
        <label htmlFor="email">{t("Email address")}</label>
        <input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          required
        />
        <label htmlFor="password">{t("Password")}</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
        <button className="primary" disabled={!auth || busy}>
          {t("Sign in")}
        </button>
        {(!auth || error) && (
          <p role="alert">
            {text(error || "Handler sign-in is not configured.")}
          </p>
        )}
      </form>
    </main>
  );
}
