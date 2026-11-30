import { LanguageProvider, LanguageToggle } from "./i18n/Language";
import { useLocale, type Locale } from "./i18n/locale";
import { lazy, Suspense, useSyncExternalStore } from "react";
import { ClaimView } from "./ClaimView";
import { Queue } from "./Queue";
import { EvaluationPage, Scoreboard } from "./Scoreboard";
import { ConfigurationPage, Improvement } from "./Improvement";
import { auth, useHandler, type SessionHandler } from "./auth";
import { SignIn } from "./SignIn";
import { CopilotSidebar } from "./CopilotSidebar";
import { Icon } from "./Icon";
import "./style.css";
import "./workspace.css";

const SettingsPage = lazy(() =>
  import("./Settings").then(({ SettingsPage }) => ({ default: SettingsPage })),
);

function subscribe(change: () => void) {
  window.addEventListener("hashchange", change);
  return () => {
    window.removeEventListener("hashchange", change);
  };
}
const readHash = () => window.location.hash.slice(1);
export function App() {
  return (
    <LanguageProvider>
      <SignIn>
        <Workspace />
      </SignIn>
    </LanguageProvider>
  );
}

const pages = {
  queue: { label: "Queue", render: () => <Queue /> },
  scoreboard: { label: "Scoreboard", render: () => <Scoreboard /> },
  improvement: {
    label: "Improvement",
    render: () => <Improvement />,
  },
  configuration: {
    label: "Configuration",
    render: () => <ConfigurationPage />,
  },
} as const;
type PageName = keyof typeof pages;

function routePage(route: string, t: Locale["t"]) {
  const [prefix, id] = route.split("/");
  if (prefix === "claims" && id)
    return { key: "queue", content: <ClaimView key={id} id={id} /> };
  if (prefix === "scoreboard" && id)
    return { key: "scoreboard", content: <EvaluationPage key={id} id={id} /> };
  if (prefix === "instructions")
    return {
      key: "configuration",
      content: <ConfigurationPage key="instructions" showInstructions />,
    };
  if (prefix === "settings")
    return {
      key: "settings",
      content: (
        <Suspense fallback={<p role="status">{t("Loading settings…")}</p>}>
          <SettingsPage />
        </Suspense>
      ),
    };
  const key = prefix as PageName;
  return Object.hasOwn(pages, key)
    ? { key, content: pages[key].render() }
    : { key: "queue", content: <Queue /> };
}

function Workspace() {
  const { t } = useLocale();
  const handler = useHandler();
  const route = useSyncExternalStore(subscribe, readHash);
  const page = routePage(route, t);
  return (
    <>
      <div className="top">
        <div className="bar">
          <a className="brand" href="#queue">
            <span className="brandmark">
              <Icon name="shield" />
            </span>
            UnderCover <em>{t("claims")}</em>
          </a>
          <nav aria-label={t("Workspace")}>
            {Object.entries(pages).map(([key, entry]) => (
              <a
                key={key}
                href={"#" + key}
                aria-current={page.key === key ? "page" : undefined}
              >
                {t(entry.label)}
              </a>
            ))}
          </nav>
          {handler && <AccountMenu handler={handler} />}
        </div>
      </div>
      <div className="workspace">
        <main>{page.content}</main>
        {handler && (
          <CopilotSidebar key={handler.handler_id} handler={handler} />
        )}
      </div>
    </>
  );
}

function AccountMenu({ handler }: { readonly handler: SessionHandler }) {
  const { t } = useLocale();
  const initials = handler.name
    .split(/\s+/)
    .map((part) => part.charAt(0))
    .slice(0, 2)
    .join("");
  return (
    <div className="session">
      <LanguageToggle />
      <button
        type="button"
        className="account-trigger"
        popoverTarget="account-menu"
        aria-label={t("Account menu")}
      >
        <span className="account-name">
          <strong>{handler.name}</strong>
          <small>
            {handler.can_approve_over_limit
              ? t("Senior Claims Handler")
              : t("Claims Handler")}
          </small>
        </span>
        <span className="avatar" aria-hidden="true">
          {initials}
        </span>
        <Icon name="chevron" />
      </button>
      <div
        id="account-menu"
        className="floating-menu account-menu"
        popover="auto"
      >
        <a
          href="#settings"
          onClick={(event) => {
            event.currentTarget
              .closest<HTMLElement>("[popover]")
              ?.hidePopover();
          }}
        >
          <Icon name="settings" />
          {t("Settings")}
        </a>
        <button
          type="button"
          popoverTarget="account-menu"
          popoverTargetAction="hide"
          onClick={() => {
            void auth?.signOut({ scope: "local" });
          }}
        >
          <Icon name="logout" />
          {t("Sign out")}
        </button>
      </div>
    </div>
  );
}
