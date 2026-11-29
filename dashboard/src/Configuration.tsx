export interface Version {
  id: number;
  reason: string;
  parent?: number | null;
  proposed_by?: string | null;
  approved_by: string | null;
  approved_at: string | null;
  diff: string;
  instructions?: string;
  recipe?: string;
  model?: string;
  reasoning_effort?: string;
  held_out?: { accuracy?: number; grade?: number | null };
}

export interface ClaimConfiguration extends Version {
  instructions: string;
  model: string;
  reasoning_effort: string;
}

function diffClass(line: string) {
  if (line.startsWith("+")) return "diff-add";
  if (line.startsWith("-")) return "diff-remove";
  return undefined;
}

export function Diff({
  value,
  label = "Changes",
}: {
  readonly value: string;
  readonly label?: string;
}) {
  return (
    <pre className="diff" aria-label={label}>
      {value.split("\n").map((line, index) => (
        <code key={String(index) + line} className={diffClass(line)}>
          {line || " "}
        </code>
      ))}
    </pre>
  );
}

export function VersionDetails({ version }: { readonly version: Version }) {
  return (
    <>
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
      <Diff
        value={version.diff || (version.instructions ?? version.recipe ?? "")}
      />
    </>
  );
}

export function CurrentConfiguration({
  value,
  showInstructions,
}: {
  readonly value: ClaimConfiguration;
  readonly showInstructions: boolean;
}) {
  return (
    <section className="panel" aria-labelledby="current-configuration">
      <h2 id="current-configuration">Current configuration</h2>
      <dl className="facts">
        <div>
          <dt>Version</dt>
          <dd className="identifier">{value.id}</dd>
        </div>
        <div>
          <dt>Reasoning effort</dt>
          <dd>{value.reasoning_effort}</dd>
        </div>
        <div>
          <dt>Configured model</dt>
          <dd>{value.model}</dd>
        </div>
      </dl>
      <details open={showInstructions || undefined}>
        <summary>Claim agent instructions</summary>
        <Diff value={value.instructions} label="Instructions" />
      </details>
    </section>
  );
}
