export const statuses = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_for_sign_off: "Waiting for sign-off",
  sent_back: "Sent back",
  decided: "Decided",
  needs_handler: "Left for a handler",
};
export type Status = keyof typeof statuses;
export const outcomes = {
  approve: "Approved",
  decline: "Declined",
  refer: "Referred",
};
export type Outcome = keyof typeof outcomes;

export const queueChangeEvent = "undercover:queue-change";

export function notifyQueueChange(awaitReview: boolean) {
  window.dispatchEvent(
    new CustomEvent(queueChangeEvent, { detail: awaitReview }),
  );
}

export interface QueueRow {
  claim_id: string;
  summary: string;
  customer_name: string;
  claim_type: string;
  submitted_on: string;
  amount_claimed: number;
  status: Status;
  review_active: boolean;
  decision_outcome: Outcome | null;
  payout: number | null;
}
export interface Claim extends Omit<
  QueueRow,
  "customer_name" | "decision_outcome" | "payout" | "review_active"
> {
  evaluation_copy: boolean;
  story: string;
  incident_date: string;
  incident_location: string;
  items: { description: string; category: string; amount: number }[];
  documents: { name: string; type: string; content: string }[];
  policy: {
    policy_id: string;
    plan: string;
    add_ons: string[];
    travelers: string[];
    purchased_on: string;
    sold_through: string;
    status: string;
    trip: {
      destination: string;
      departs_on: string;
      returns_on: string;
      trip_cost: number;
    };
  };
  customer: {
    customer_id: string;
    name: string;
    email: string;
    phone: string;
    date_of_birth: string;
    customer_since: string;
    address: Record<string, string>;
    previous_claims: {
      claim_id: string;
      filed_on: string;
      incident_date: string;
      claim_type: string;
      summary: string;
      outcome: string;
      amount_paid: number;
    }[];
  };
  plan: Record<string, string | number>;
  decision: {
    outcome: Outcome;
    payout: number;
    reason: string;
    section: string;
    manual_version?: string;
    manual_sections?: number[];
    calculation?: { step: string; amount: number }[] | string | null;
    decided_by?: string | null;
    decided_at?: string | null;
    signed_off_by?: string | null;
    signed_off_at?: string | null;
    hold_reason?: string;
  } | null;
  returned_decisions?: {
    id: number;
    handler_name: string;
    note: string;
    returned_at: string;
    decision: NonNullable<Claim["decision"]>;
  }[];
  payment: {
    amount: number;
    handler_id: string | null;
    paid_at: string;
    signed_off_at?: string | null;
  } | null;
}
export interface Step {
  id: number;
  recorded_at: string;
  message: string;
  detail?: {
    kind: "tool" | "lookup" | "refusal" | "memory_search" | "memory_save";
    name: string;
    main_input: string;
    source: "backend" | "gateway" | "context" | "memory" | null;
    lookups: Lookup[];
  } | null;
}
export interface Lookup {
  file: string;
  system: string;
  owner: string;
  reviewed: string;
  item: string;
}
export interface Handler {
  handler_id: string;
  name: string;
  can_approve_over_limit: boolean;
}
const currencies = {
  en: new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }),
  "zh-CN": new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "USD",
  }),
};
export const money = (value: number, locale: Locale = "en") =>
  currencies[locale].format(value);
export const label = (value: string) =>
  value.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
type Locale = "en" | "zh-CN";
const dateFields = {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
} as const;
const timeFields = {
  ...dateFields,
  hour: "numeric",
  minute: "2-digit",
  second: "2-digit",
  timeZoneName: "short",
} as const;
const dates = {
  en: new Intl.DateTimeFormat("en-US", dateFields),
  "zh-CN": new Intl.DateTimeFormat("zh-CN", dateFields),
};
const times = {
  en: new Intl.DateTimeFormat("en-US", timeFields),
  "zh-CN": new Intl.DateTimeFormat("zh-CN", timeFields),
};
export const date = (value: string, locale: Locale = "en") =>
  dates[locale].format(new Date(value));
export const dateTime = (value: string, locale: Locale = "en") =>
  times[locale].format(new Date(value));
