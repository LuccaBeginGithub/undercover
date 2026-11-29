import { api } from "./api";
import { actionAuthorization } from "./auth";

export interface ConversationSummary {
  id: string;
  title: string | null;
  updated_at?: string;
}

export interface Confirmation {
  id: string;
  claim_id: string;
  customer: string;
  payout: number;
  reason: string;
}

export interface PilotReport {
  criteria: {
    criterion: string;
    target: string;
    actual: string | null;
    met: boolean | null;
  }[];
  evaluation_id: string | null;
  detail: string | null;
}

export type ToolKind =
  "claim" | "customer" | "context" | "work" | "memory" | "action";

export interface CopilotStep {
  id: string;
  kind: ToolKind;
  name: string;
  main_input: string;
  inputs: string;
  status: "working" | "done" | "refused" | "failed";
  result: string | null;
  reason: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface Turn {
  id: string;
  message: string;
  answer: string | null;
  error: string | null;
  status: "working" | "waiting" | "done" | "failed" | "stopped";
  confirmation: Confirmation | null;
  report: PilotReport | null;
  model: string;
  calls: number;
  cost: number;
  created_at: string;
  working_since: string;
  finished_at: string | null;
  steps: CopilotStep[];
}

export interface Conversation extends ConversationSummary {
  turns: Turn[];
}

export const conversationPath = (id: string) =>
  "copilot/conversations/" + encodeURIComponent(id);

export const loadConversations = () =>
  api<ConversationSummary[]>("copilot/conversations");

export function pollTurn(value?: Conversation | null) {
  return value?.turns.at(-1)?.status === "working" ? 1000 : 0;
}

export async function sendCopilot(
  path: string,
  value: object,
  authorization: string,
) {
  return api<{ turn_id: string }>(path, {
    method: "POST",
    headers: {
      Authorization: authorization,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(value),
  });
}

export async function createConversation(authorization = "") {
  const token = authorization || (await actionAuthorization());
  return api<ConversationSummary>("copilot/conversations", {
    method: "POST",
    headers: { Authorization: token },
  });
}
