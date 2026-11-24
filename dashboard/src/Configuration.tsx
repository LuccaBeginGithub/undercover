import { api, useResource } from "./api";
import { Notice } from "./Shared";

export interface Version {
  id: number;
  reason: string;
  approved_by: string | null;
  approved_at: string | null;
  diff: string;
  instructions?: string;
  recipe?: string;
  model?: string;
  reasoning_effort?: string;
  held_out?: { accuracy?: number; grade?: number | null };
}

function diffClass(line: string) {
  if (line.startsWith("+")) return "diff-add";
  if (line.startsWith("-")) return "diff-remove";
  return undefined;
}

export function Diff({ value }: { readonly value: string }) {
  return (
    <pre className="diff" aria-label="Changes">
      {value.split("\n").map((line, index) => (
        <code key={String(index) + line} className={diffClass(line)}>
          {line || " "}
        </code>
      ))}
    </pre>
  );
}

export function VersionList({
  versions,
  current,
}: {
  readonly versions: Version[];
  readonly current?: number;
}) {
  return versions.map((version) => (
    <details
      className="panel"
      key={version.id}
      open={version.id === current ? true : undefined}
    >
      <summary>
        Version {version.id}
        {version.id === current ? " · Current" : ""}
      </summary>
      <p>{version.reason}</p>
      {version.model && (
        <p>
          {version.model} · {version.reasoning_effort} reasoning
        </p>
      )}
      {version.approved_at && (
        <p>
          Approved by {version.approved_by} ·{" "}
          {new Date(version.approved_at).toLocaleString()}
        </p>
      )}
      {version.held_out?.accuracy !== undefined && (
        <p>
          {(version.held_out.accuracy * 100).toFixed(1)}% held-out accuracy ·
          Grade {version.held_out.grade?.toFixed(2) ?? "unavailable"}
        </p>
      )}
      <Diff
        value={version.diff || (version.instructions ?? version.recipe ?? "")}
      />
    </details>
  ));
}

const load = () =>
  api<{ current: number; versions: Version[] }>("configuration");

export function Configuration() {
  const { data, error, refresh } = useResource(load);
  return (
    <div className="stack">
      <header className="page-title">
        <div>
          <h1>Configuration</h1>
          <p>
            Review the current claim agent instructions and earlier versions.
          </p>
        </div>
      </header>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading configuration…</p>}
      {data && <VersionList versions={data.versions} current={data.current} />}
    </div>
  );
}
