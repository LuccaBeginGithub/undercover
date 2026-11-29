import { api } from "./api";
import type { Outcome, Status } from "./claims";

export interface RunClaim {
  claim_id: string;
  status: Status;
  outcome: Outcome | null;
  cents: number | null;
  started_at: string | null;
  cost: number;
  seconds: number;
  reason: string | null;
}

export interface Run {
  id: string;
  status: "running" | "finished" | "stopped";
  recoverable?: boolean;
  stop_reason?: string | null;
  concurrency: number;
  started_at: string;
  items: RunClaim[];
  outcomes: Record<Outcome, number>;
  cost: number;
  seconds: number;
  claim_seconds: number;
  missing_usage: number;
}

export const maxConcurrency = 25;
export const validConcurrency = (value: number) =>
  Number.isInteger(value) && value >= 1 && value <= maxConcurrency;

export const seconds = (value: number) => value.toFixed(1) + " s";
export const cost = (value: number) => "$" + value.toFixed(4);
export const runTone = {
  running: "in_progress",
  finished: "decided",
  stopped: "needs_handler",
} as const;

export function startRun(path: string, options: object) {
  return api<{ id: string }>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options),
  });
}
