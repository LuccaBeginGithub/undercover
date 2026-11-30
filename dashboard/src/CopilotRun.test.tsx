import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Reply from "./CopilotReply";
import { CopilotRun } from "./CopilotRun";
import type { Turn } from "./copilot";
import { LanguageProvider, LanguageToggle } from "./i18n/Language";

afterEach(() => {
  cleanup();
  localStorage.removeItem("undercover-language");
});

const turn: Turn = {
  id: "turn",
  message: "Review this",
  answer: null,
  error: null,
  confirmation: null,
  report: null,
  status: "working",
  model: "DeepSeek",
  calls: 1,
  cost: 0.001,
  created_at: "2026-04-01T09:00:00Z",
  working_since: "2026-04-01T09:00:00Z",
  finished_at: "2026-04-01T09:00:04Z",
  steps: [
    {
      id: "step",
      kind: "context",
      name: "read_section",
      main_input: "3",
      inputs: '{"document":"wording","number":3}',
      status: "refused",
      result: null,
      reason: "Source was unavailable.",
      started_at: "2026-04-01T09:00:00Z",
      finished_at: "2026-04-01T09:00:02Z",
    },
  ],
};

it("renders a local claim link and table as Markdown", () => {
  render(
    <Reply
      text={
        '| Claim | Outcome |\n| --- | --- |\n| CLM-1001 | Approved |\n\n[External](https://invalid.test) <img src="https://invalid.test">'
      }
    />,
  );
  expect(screen.getByRole("table")).toBeDefined();
  expect(
    screen.getByRole("link", { name: "CLM-1001" }).getAttribute("href"),
  ).toBe("#claims/CLM-1001");
  expect(screen.queryByRole("link", { name: "External" })).toBeNull();
  expect(screen.queryByRole("img")).toBeNull();
});

it("renders the saved payment card and passes the chosen answer", () => {
  const respond = vi.fn();
  const pending: Turn = {
    ...turn,
    status: "waiting",
    confirmation: {
      id: "saved",
      claim_id: "CLM-1001",
      customer: "Maya Patel",
      payout: 1420,
      reason: "Backed by receipts.",
    },
  };
  render(<CopilotRun turn={pending} disabled={false} onConfirm={respond} />);
  expect(screen.getByText("$1,420.00")).toBeDefined();
  expect(screen.getByText("Source was unavailable.")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  fireEvent.click(screen.getByRole("button", { name: "Sign off and pay" }));
  expect(respond.mock.calls).toEqual([
    [pending, false],
    [pending, true],
  ]);
});

it("renders saved measures and unavailable figures", () => {
  const done: Turn = {
    ...turn,
    status: "done",
    answer: "Scores are unavailable.",
    report: {
      criteria: [
        { criterion: "Accuracy", target: "85.0%", actual: null, met: null },
      ],
      detail: "Evaluation stopped.",
      evaluation_id: "run-check",
    },
  };
  render(<CopilotRun turn={done} disabled={false} onConfirm={vi.fn()} />);
  expect(
    screen.getByRole("table", { name: "Pilot success criteria" }),
  ).toBeDefined();
  expect(screen.getAllByText("Unavailable")).toHaveLength(2);
  expect(
    screen.getByRole("link", { name: "Open evaluation" }).getAttribute("href"),
  ).toBe("#scoreboard/run-check");
});

it("translates the report and tool labels during a language switch", () => {
  const done: Turn = {
    ...turn,
    status: "done",
    answer: "All three pilot success criteria are met.",
    report: {
      criteria: [
        {
          criterion: "Payments over the limit",
          target: "All above $1,000.00 signed off",
          actual: "2 of 2 signed off",
          met: true,
        },
      ],
      detail: null,
      evaluation_id: "saved-report",
    },
  };
  render(
    <LanguageProvider>
      <LanguageToggle />
      <CopilotRun turn={done} disabled={false} onConfirm={vi.fn()} />
    </LanguageProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Language · 中文" }));
  expect(screen.getByRole("table", { name: "试点成功标准" })).toBeDefined();
  expect(screen.getByText("超过 $1,000.00 的付款全部签核")).toBeDefined();
  expect(screen.getByText("2 笔中已签核 2 笔")).toBeDefined();
  expect(screen.getByText("已达标")).toBeDefined();
  expect(screen.getByText("读取条款").getAttribute("title")).toBe(
    "read_section",
  );
  expect(screen.getByText("Source was unavailable.")).toBeDefined();
});

it("keeps retrieved records visible when Copilot cannot finish its reply", () => {
  const failed: Turn = {
    ...turn,
    status: "failed",
    error: "Copilot's model service is temporarily unavailable.",
    steps: [{ ...turn.steps[0], status: "done", result: "Saved policy text" }],
  };
  render(<CopilotRun turn={failed} disabled={false} onConfirm={vi.fn()} />);
  expect(screen.getByRole("alert").textContent).toContain(
    "Expand the completed tool cards",
  );
  expect(screen.getByText("Saved policy text")).toBeDefined();
});
