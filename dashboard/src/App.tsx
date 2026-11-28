import { useSyncExternalStore } from "react";
import { ClaimView } from "./ClaimView";
import { Queue } from "./Queue";
import { EvaluationPage, Scoreboard } from "./Scoreboard";
import { Improvement } from "./Improvement";
import { SettingsPage } from "./Settings";
import { auth, useHandler } from "./auth";
import { SignIn } from "./SignIn";
import { CopilotSidebar } from "./CopilotSidebar";
import "./style.css";

function subscribe(change: () => void) {
  window.addEventListener("hashchange", change);
  return () => {
    window.removeEventListener("hashchange", change);
  };
}
const readHash = () => window.location.hash.slice(1);
export function App() {
  return (
    <SignIn>
      <Workspace />
    </SignIn>
  );
}

const pages = {
  queue: { label: "Claims queue", render: () => <Queue /> },
  scoreboard: { label: "Scoreboard", render: () => <Scoreboard /> },
  improvement: {
    label: "Agent Improvement",
    render: () => <Improvement />,
  },
  settings: { label: "Settings", render: () => <SettingsPage /> },
};
type PageName = keyof typeof pages;

function routePage(route: string) {
  const [prefix, id] = route.split("/");
  if (prefix === "claims" && id)
    return { key: "queue", content: <ClaimView key={id} id={id} /> };
  if (prefix === "scoreboard" && id)
    return { key: "scoreboard", content: <EvaluationPage key={id} id={id} /> };
  if (prefix === "configuration" || prefix === "instructions")
    return {
      key: "improvement",
      content: (
        <Improvement
          key={prefix}
          showInstructions={prefix === "instructions"}
          showVersions={prefix === "configuration"}
        />
      ),
    };
  const key = prefix as PageName;
  return Object.hasOwn(pages, key)
    ? { key, content: pages[key].render() }
    : { key: "queue", content: <Queue /> };
}

function Workspace() {
  const handler = useHandler();
  const route = useSyncExternalStore(subscribe, readHash);
  const page = routePage(route);
  return (
    <>
      <div className="top">
        <div className="bar">
          <a className="brand" href="#queue">
            <span className="brandmark" aria-hidden="true">
              U
            </span>
            UnderCover
          </a>
          <nav aria-label="Workspace">
            {Object.entries(pages).map(([key, entry]) => (
              <a
                key={key}
                href={"#" + key}
                aria-current={page.key === key ? "page" : undefined}
              >
                {entry.label}
              </a>
            ))}
          </nav>
          <div className="session">
            <span>{handler?.name}</span>
            <button
              onClick={() => {
                void auth?.signOut({ scope: "local" });
              }}
            >
              Sign out
            </button>
          </div>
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
