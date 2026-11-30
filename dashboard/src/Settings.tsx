import { useLocale } from "./i18n/locale";
import { useState, type SubmitEvent } from "react";
import { api, useResource } from "./api";
import { useHandler } from "./auth";
import { ChangeDialog } from "./ChangeDialog";
import { Notice } from "./Shared";

const measures = {
  accuracy: "Accuracy",
  grade: "Grade",
  cost_per_claim: "Cost per claim",
  seconds_per_claim: "Time per claim",
} as const;
interface Values {
  approval_limit_cents: number;
  budget: number;
  concurrency: number;
  objectives: { accuracy: number; grade: number };
  noise: Record<keyof typeof measures, number>;
  tolerance: Record<keyof typeof measures, number>;
}
interface SettingsData {
  values: Values;
  models: Record<
    string,
    {
      reasoning_efforts: string[];
      input_price: number | null;
      output_price: number | null;
    }
  >;
  last_change: { handler_id: string; changed_at: string } | null;
}
const load = () => api<SettingsData>("settings");

function Numeric({
  label,
  name,
  value,
  step = "any",
  max,
}: {
  readonly label: string;
  readonly name: string;
  readonly value: number;
  readonly step?: string;
  readonly max?: number;
}) {
  return (
    <label>
      {label}
      <input
        name={name}
        type="number"
        min="0"
        max={max}
        step={step}
        required
        defaultValue={value}
      />
    </label>
  );
}

function SettingsForm({
  values,
  refresh,
}: {
  readonly values: Values;
  readonly refresh: () => void;
}) {
  const { t } = useLocale();
  const senior = useHandler()?.can_approve_over_limit;
  const [pending, setPending] = useState<Values>();
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  function prepare(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const number = (key: string) => Number(data.get(key));
    const limits = (prefix: string) => ({
      accuracy: number(prefix + ".accuracy"),
      grade: number(prefix + ".grade"),
      cost_per_claim: number(prefix + ".cost_per_claim"),
      seconds_per_claim: number(prefix + ".seconds_per_claim"),
    });
    setPending({
      approval_limit_cents: Math.round(number("approval") * 100),
      budget: number("budget"),
      concurrency: number("concurrency"),
      objectives: { accuracy: number("accuracy"), grade: number("grade") },
      noise: limits("noise"),
      tolerance: limits("tolerance"),
    });
  }
  async function save() {
    setSaving(true);
    setError("");
    try {
      await api("settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pending),
      });
      refresh();
    } catch (problem) {
      setError(
        problem instanceof Error ? problem.message : "Unable to save settings.",
      );
    } finally {
      setSaving(false);
      setPending(undefined);
    }
  }
  return (
    <form className="panel stack" onSubmit={prepare}>
      <h2>{t("Claims and improvement")}</h2>
      {!senior && (
        <p>{t("A senior claims handler can change platform settings.")}</p>
      )}
      <fieldset className="settings-fields" disabled={!senior || saving}>
        <Numeric
          label={t("Approval limit (USD)")}
          name="approval"
          step="0.01"
          value={values.approval_limit_cents / 100}
        />
        <Numeric
          label={t("Round budget (USD)")}
          name="budget"
          value={values.budget}
        />
        <Numeric
          label={t("Claim agents per evaluation")}
          name="concurrency"
          step="1"
          max={25}
          value={values.concurrency}
        />
        <Numeric
          label={t("Held-out accuracy objective (0–1)")}
          name="accuracy"
          max={1}
          value={values.objectives.accuracy}
        />
        <Numeric
          label={t("Judge grade objective (0–3)")}
          name="grade"
          max={3}
          value={values.objectives.grade}
        />
        {(["noise", "tolerance"] as const).flatMap((group) =>
          (Object.keys(measures) as (keyof typeof measures)[]).map((key) => (
            <Numeric
              key={group + key}
              label={t(
                group === "noise" ? "{measure} noise" : "{measure} tolerance",
                { measure: t(measures[key]) },
              )}
              name={group + "." + key}
              value={values[group][key]}
            />
          )),
        )}
      </fieldset>
      {senior && (
        <button className="primary settings-save" disabled={saving}>
          {t("Save settings")}
        </button>
      )}
      {error && <Notice message={error} />}
      {pending && (
        <ChangeDialog
          title={t("Save platform settings?")}
          disabled={saving}
          confirm={() => {
            void save();
          }}
          cancel={() => {
            setPending(undefined);
          }}
        >
          <p>
            {t(
              "The approval limit applies to new decisions. Open rounds keep their saved settings.",
            )}
          </p>
        </ChangeDialog>
      )}
    </form>
  );
}

function Appearance() {
  const { t } = useLocale();
  const [theme, setTheme] = useState(
    () => localStorage.getItem("undercover-theme") ?? "system",
  );
  return (
    <section className="panel appearance">
      <h2>{t("Appearance")}</h2>
      <label>
        {t("Color theme")}{" "}
        <select
          className="field-control"
          value={theme}
          onChange={(event) => {
            const value = event.target.value;
            setTheme(value);
            localStorage.setItem("undercover-theme", value);
            document.documentElement.dataset.theme = value;
          }}
        >
          <option value="system">{t("Same as computer")}</option>
          <option value="light">{t("Light")}</option>
          <option value="dark">{t("Dark")}</option>
        </select>
      </label>
    </section>
  );
}

export function SettingsPage() {
  const { t, localDateTime, effort } = useLocale();
  const { data, error, refresh } = useResource(load);
  return (
    <div className="stack">
      <header className="page-title">
        <div>
          <h1>{t("Settings")}</h1>
          <p>
            {t(
              "Manage approval limits, improvement objectives and appearance.",
            )}
          </p>
        </div>
      </header>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">{t("Loading settings…")}</p>}
      {data && (
        <>
          <SettingsForm values={data.values} refresh={refresh} />
          {data.last_change && (
            <p>
              {t("Last changed by {name}", {
                name: data.last_change.handler_id,
              })}{" "}
              · {localDateTime(data.last_change.changed_at)}
            </p>
          )}
          <section className="panel table-scroll">
            <h2>{t("Allowed models")}</h2>
            <table>
              <thead>
                <tr>
                  <th>{t("Model")}</th>
                  <th>{t("Reasoning effort")}</th>
                  <th className="numeric">
                    {t("Input (USD / million tokens)")}
                  </th>
                  <th className="numeric">
                    {t("Output (USD / million tokens)")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.models).map(([name, model]) => (
                  <tr key={name}>
                    <th scope="row">{name}</th>
                    <td>{model.reasoning_efforts.map(effort).join(", ")}</td>
                    <td className="numeric">{model.input_price ?? "—"}</td>
                    <td className="numeric">{model.output_price ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
      <Appearance />
    </div>
  );
}
