import { useLocale } from "./i18n/locale";
import { Fragment, useId, useState, type ReactNode } from "react";
import { api, useResource } from "./api";
import { VersionDetails, type Version } from "./Configuration";
import {
  RoundDetails,
  RoundStatus,
  VerdictLabel,
  type Round,
} from "./ImprovementRound";
import { cost } from "./runs";
import { Badge, Notice } from "./Shared";

interface History {
  versions: Version[];
  rounds: Round[];
}

const loadHistory = () => api<History>("improvement/history");
const loadRecipes = () =>
  api<{ current: number; versions: Version[] }>("improvement/recipes");

interface HistoryRow {
  id: string;
  title: string;
  marker?: ReactNode;
  cells: ReactNode[];
  details: () => ReactNode;
}

function HistoryTable({
  name,
  columns,
  rows,
}: {
  readonly name: string;
  readonly columns: string[];
  readonly rows: HistoryRow[];
}) {
  const prefix = useId();
  const [expanded, setExpanded] = useState("");
  return (
    <div className="table-scroll" role="region" aria-label={name}>
      <table className="data-table history-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th scope="col" key={column}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, title, marker, cells, details }) => {
            const open = expanded === id;
            return (
              <Fragment key={id}>
                <tr>
                  <th scope="row">
                    <div className="history-label">
                      <button
                        type="button"
                        className="table-link"
                        aria-expanded={open}
                        aria-controls={prefix + id}
                        onClick={() => {
                          setExpanded(open ? "" : id);
                        }}
                      >
                        {title}
                      </button>
                      {marker}
                    </div>
                  </th>
                  {cells.map((cell, index) => (
                    <td key={columns[index + 1]}>{cell}</td>
                  ))}
                </tr>
                <tr className="history-detail" hidden={!open}>
                  <td colSpan={columns.length} id={prefix + id}>
                    {open && details()}
                  </td>
                </tr>
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function VersionsTried({
  history,
  current,
}: {
  readonly history: History;
  readonly current: number;
}) {
  const { t } = useLocale();
  const candidates = new Map(
    history.rounds.flatMap((round) =>
      round.candidate === null ? [] : [[round.candidate, round]],
    ),
  );
  const versions = history.versions.filter(
    (version) =>
      version.held_out?.accuracy !== undefined || candidates.has(version.id),
  );
  if (!versions.length)
    return (
      <p className="empty">
        {t("No version tried yet. Start a round to try one.")}
      </p>
    );

  return (
    <HistoryTable
      name={t("Versions tried table")}
      columns={[
        t("Version"),
        t("What changed"),
        t("Held-out accuracy"),
        t("Grade"),
        t("Verdict"),
      ]}
      rows={versions.map((version) => {
        const verdict = candidates.get(version.id)?.verdict;
        const accuracy = version.held_out?.accuracy;
        return {
          id: String(version.id),
          title: t("Version {number}", { number: version.id }),
          marker: version.id === current && (
            <Badge tone="in_progress" text={t("Current")} />
          ),
          cells: [
            <span className="wrap-cell">{version.reason}</span>,
            accuracy === undefined ? "—" : (accuracy * 100).toFixed(1) + "%",
            version.held_out?.grade?.toFixed(2) ?? "—",
            verdict ? <VerdictLabel verdict={verdict} /> : "—",
          ],
          details: () => <VersionDetails version={version} />,
        };
      })}
    />
  );
}

function SavedRounds({ rounds }: { readonly rounds: Round[] }) {
  const { t, dateTime } = useLocale();
  return (
    <HistoryTable
      name={t("Past rounds")}
      columns={[
        t("Started"),
        t("Status"),
        t("Candidate"),
        t("Spent"),
        t("Verdict"),
      ]}
      rows={rounds.map((round) => ({
        id: round.id,
        title: dateTime(round.started_at),
        cells: [
          <RoundStatus round={round} />,
          round.candidate
            ? t("Version {number}", { number: round.candidate })
            : "—",
          <span className="table-number">{cost(round.cost)}</span>,
          round.verdict ? <VerdictLabel verdict={round.verdict} /> : "—",
        ],
        details: () => <RoundDetails round={round} />,
      }))}
    />
  );
}

export function ImprovementHistory({
  current,
  revision,
  round,
  controls,
}: {
  readonly current: number;
  readonly revision: string;
  readonly round?: ReactNode;
  readonly controls?: ReactNode;
}) {
  const { t } = useLocale();
  const { data, error, refresh } = useResource(loadHistory, 0, revision);
  return (
    <>
      <section className="panel table-panel" aria-labelledby="versions-tried">
        <div className="panel-heading">
          <h2 id="versions-tried">{t("Versions tried")}</h2>
        </div>
        {error && <Notice message={error} retry={refresh} />}
        {!data && !error && (
          <p className="empty" role="status">
            {t("Loading versions…")}
          </p>
        )}
        {data && <VersionsTried history={data} current={current} />}
      </section>
      <section
        className="panel table-panel"
        aria-labelledby="improvement-rounds"
      >
        <div className="panel-heading">
          <h2 id="improvement-rounds">{t("Rounds")}</h2>
          {controls}
        </div>
        {round}
        {data && data.rounds.length > 0 && <SavedRounds rounds={data.rounds} />}
        {!round && data?.rounds.length === 0 && (
          <p className="empty">
            {t(
              "No rounds yet. A round evaluates the current claim agent and proposes a change for a handler to review.",
            )}
          </p>
        )}
      </section>
    </>
  );
}

export function Recipes({ revision }: { readonly revision: string }) {
  const { t } = useLocale();
  const { data, error, refresh } = useResource(loadRecipes, 0, revision);
  return (
    <section
      className="panel table-panel"
      aria-labelledby="improvement-recipes"
    >
      <div className="panel-heading">
        <div>
          <h2 id="improvement-recipes">{t("Recipes")}</h2>
          <p className="muted">
            {t(
              "The steps the improver follows in each round. A round may propose a new recipe for the next.",
            )}
          </p>
        </div>
      </div>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && (
        <p className="empty" role="status">
          {t("Loading recipes…")}
        </p>
      )}
      {data && (
        <HistoryTable
          name={t("Recipe versions")}
          columns={[
            t("Recipe"),
            t("What changed"),
            t("Reason"),
            t("Proposed by"),
            t("Approved by"),
          ]}
          rows={data.versions.map((version) => ({
            id: String(version.id),
            title: t("Recipe {number}", { number: version.id }),
            marker: version.id === data.current && (
              <Badge tone="in_progress" text={t("Current")} />
            ),
            cells: [
              version.parent
                ? t("Revision of recipe {number}", { number: version.parent })
                : t("Initial recipe"),
              <span className="wrap-cell">{version.reason}</span>,
              version.proposed_by ? t("Improver") : t("Claims team"),
              version.approved_by ?? t("No approval required"),
            ],
            details: () => <VersionDetails version={version} />,
          }))}
        />
      )}
    </section>
  );
}
