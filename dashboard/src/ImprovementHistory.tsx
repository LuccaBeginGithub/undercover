import { useState } from "react";
import { api, useResource } from "./api";
import { VersionDetails, type Version } from "./Configuration";
import {
  RoundDetails,
  RoundStatus,
  VerdictLabel,
  type Round,
} from "./ImprovementRound";
import { Notice } from "./Shared";

interface History {
  versions: Version[];
  rounds: Round[];
}

const loadVersions = () => api<History>("improvement/history");
const loadRecipes = () =>
  api<{ current: number; versions: Version[] }>("improvement/recipes");

function SavedRound({
  round,
  expanded = false,
}: {
  readonly round: Round;
  readonly expanded?: boolean;
}) {
  return (
    <details open={expanded || undefined}>
      <summary>
        {new Date(round.started_at).toLocaleString()} ·{" "}
        <RoundStatus round={round} />
      </summary>
      <RoundDetails round={round} />
    </details>
  );
}

function VersionHistory({
  current,
  revision,
}: {
  readonly current?: number;
  readonly revision: string;
}) {
  const { data, error, refresh } = useResource(loadVersions, 0, revision);
  const roundsByCandidate = new Map<number | null, Round[]>();
  for (const round of data?.rounds ?? []) {
    const group = roundsByCandidate.get(round.candidate) ?? [];
    group.push(round);
    roundsByCandidate.set(round.candidate, group);
  }
  const otherRounds = roundsByCandidate.get(null) ?? [];
  return (
    <div className="history-content">
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading configuration history…</p>}
      {data?.versions.map((version) => {
        const rounds = roundsByCandidate.get(version.id) ?? [];
        const verdict = rounds[0]?.verdict;
        const accuracy = version.held_out?.accuracy;
        return (
          <details key={version.id}>
            <summary>
              <span className="version-summary">
                <span>
                  Version {version.id}
                  {version.id === current && " · Current"}
                </span>
                {verdict && (
                  <span>
                    <VerdictLabel verdict={verdict} />
                  </span>
                )}
                {accuracy !== undefined && (
                  <span className="version-scores">
                    {(accuracy * 100).toFixed(1)}% held-out accuracy · Grade{" "}
                    {version.held_out?.grade?.toFixed(2) ?? "unavailable"}
                  </span>
                )}
              </span>
            </summary>
            <VersionDetails version={version} />
            {rounds.map((round) => (
              <SavedRound key={round.id} round={round} expanded />
            ))}
          </details>
        );
      })}
      {otherRounds.length > 0 && (
        <section aria-labelledby="rounds-without-candidate">
          <h3 id="rounds-without-candidate">Rounds without a candidate</h3>
          {otherRounds.map((round) => (
            <SavedRound key={round.id} round={round} />
          ))}
        </section>
      )}
    </div>
  );
}

function RecipeHistory({ revision }: { readonly revision: string }) {
  const { data, error, refresh } = useResource(loadRecipes, 0, revision);
  return (
    <div className="history-content">
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading recipe history…</p>}
      {data?.versions.map((version) => (
        <details key={version.id}>
          <summary>
            Recipe {version.id}
            {version.id === data.current && " · Current"}
          </summary>
          <VersionDetails version={version} />
        </details>
      ))}
    </div>
  );
}

export function ImprovementHistory({
  current,
  revision,
  showVersions,
}: {
  readonly current?: number;
  readonly revision: string;
  readonly showVersions: boolean;
}) {
  const [versionsOpen, setVersionsOpen] = useState(showVersions);
  const [recipesOpen, setRecipesOpen] = useState(false);
  return (
    <>
      <details
        className="panel history-panel"
        open={versionsOpen}
        onToggle={(event) => {
          setVersionsOpen(event.currentTarget.open);
        }}
      >
        <summary>Configuration history</summary>
        {versionsOpen && (
          <VersionHistory current={current} revision={revision} />
        )}
      </details>
      <details
        className="panel history-panel"
        open={recipesOpen}
        onToggle={(event) => {
          setRecipesOpen(event.currentTarget.open);
        }}
      >
        <summary>Improver recipe history</summary>
        {recipesOpen && <RecipeHistory revision={revision} />}
      </details>
    </>
  );
}
