import { useSyncExternalStore } from "react";
import { api, useResource } from "./api";
import { ClaimView } from "./ClaimView";
import { Queue } from "./Queue";
import { EvaluationPage, Scoreboard } from "./Scoreboard";
import { Notice } from "./Shared";
import "./style.css";

function subscribe(change: () => void) {
  window.addEventListener("hashchange", change);
  return () => {
    window.removeEventListener("hashchange", change);
  };
}
const readHash = () => window.location.hash.slice(1);
const loadInstructions = () => api<string>("instructions");

function InstructionText({
  title,
  text,
}: {
  readonly title: string;
  readonly text: string;
}) {
  return (
    <article className="panel instructions">
      <h2>{title}</h2>
      {text
        .trim()
        .split(/\n\s*\n/)
        .map((paragraph) => (
          <p key={paragraph}>{paragraph}</p>
        ))}
    </article>
  );
}
function Instructions() {
  const { data, error, refresh } = useResource(loadInstructions);
  return (
    <>
      <header className="page-title">
        <div>
          <p className="eyebrow">UnderCover Agent</p>
          <h1>Agent instructions</h1>
        </div>
        <span className="counter">Read only</span>
      </header>
      {error && <Notice message={error} retry={refresh} />}
      {data ? (
        <div className="instruction-panels">
          <InstructionText title="Working a claim" text={data} />
        </div>
      ) : (
        !error && <p role="status">Loading instructions…</p>
      )}
    </>
  );
}
export function App() {
  const route = useSyncExternalStore(subscribe, readHash);
  const instructions = route === "instructions";
  const id = route.startsWith("claims/") ? route.slice(7) : "";
  const scoreboard = route === "scoreboard" || route.startsWith("scoreboard/");
  const evaluationId = scoreboard ? route.slice(11) : "";
  let page = <Queue />;
  if (instructions) page = <Instructions />;
  if (scoreboard)
    page = evaluationId ? (
      <EvaluationPage key={evaluationId} id={evaluationId} />
    ) : (
      <Scoreboard />
    );
  if (id) page = <ClaimView key={id} id={id} />;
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
            <a
              href="#queue"
              aria-current={instructions || scoreboard ? undefined : "page"}
            >
              Claims queue
            </a>
            <a
              href="#scoreboard"
              aria-current={scoreboard ? "page" : undefined}
            >
              Scoreboard
            </a>
            <a
              href="#instructions"
              aria-current={instructions ? "page" : undefined}
            >
              Agent instructions
            </a>
          </nav>
        </div>
      </div>
      <main>{page}</main>
    </>
  );
}
