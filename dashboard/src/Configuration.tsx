import { useLocale } from "./i18n/locale";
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
  label,
}: {
  readonly value: string;
  readonly label?: string;
}) {
  const { t } = useLocale();
  return (
    <pre className="diff" aria-label={label ?? t("Changes")}>
      {value.split("\n").map((line, index) => (
        <code key={String(index) + line} className={diffClass(line)}>
          {line || " "}
        </code>
      ))}
    </pre>
  );
}

export function VersionDetails({ version }: { readonly version: Version }) {
  const { t, effort, localDateTime } = useLocale();
  return (
    <>
      <p>{version.reason}</p>
      {version.model && (
        <p>
          {version.model} ·{" "}
          {t("{effort} reasoning", {
            effort: effort(version.reasoning_effort ?? ""),
          })}
        </p>
      )}
      {version.approved_at && (
        <p>
          {t("Approved by {name}", { name: version.approved_by ?? "—" })} ·{" "}
          {localDateTime(version.approved_at)}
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
  const { t, effort } = useLocale();
  return (
    <section className="panel" aria-labelledby="current-configuration">
      <h2 id="current-configuration">{t("Current configuration")}</h2>
      <dl className="facts">
        <div>
          <dt>{t("Version")}</dt>
          <dd className="identifier">{value.id}</dd>
        </div>
        <div>
          <dt>{t("Reasoning effort")}</dt>
          <dd>{effort(value.reasoning_effort)}</dd>
        </div>
        <div>
          <dt>{t("Configured model")}</dt>
          <dd>{value.model}</dd>
        </div>
      </dl>
      <details open={showInstructions || undefined}>
        <summary>{t("Claim agent instructions")}</summary>
        <Diff value={value.instructions} label={t("Instructions")} />
      </details>
    </section>
  );
}
