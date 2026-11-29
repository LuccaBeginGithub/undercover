import { useCallback, useEffect, useRef, useState } from "react";
import { api, useResource } from "./api";
import { actionAuthorization, type SessionHandler } from "./auth";
import {
  conversationPath,
  createConversation,
  loadConversations,
  pollTurn,
  sendCopilot,
  type Conversation,
  type ConversationSummary,
  type Turn,
} from "./copilot";
import { CopilotRun } from "./CopilotRun";
import { Icon } from "./Icon";
import { dateTime, notifyQueueChange } from "./claims";
import "./copilot.css";

const collapseKey = "undercover.copilot.collapsed";
const suggestions = [
  "What needs me today?",
  "How did the latest dispatch go?",
  "Are we meeting the success criteria we agreed?",
  "What does the policy wording say about baggage delays?",
];

function useConversation(handlerId: string) {
  const sessionKey = "undercover.copilot." + handlerId;
  const [selected, select] = useState(
    () => localStorage.getItem(sessionKey) ?? "",
  );
  const history = useResource(loadConversations);
  const load = useCallback(
    () =>
      selected
        ? api<Conversation>(conversationPath(selected))
        : Promise.resolve(null),
    [selected],
  );
  const resource = useResource(load, pollTurn, selected);
  const current = resource.data?.id === selected ? resource.data : null;
  function choose(id: string) {
    select(id);
    localStorage.setItem(sessionKey, id);
  }
  return { history, resource, current, selected, choose };
}

function useQueueActionWatcher(turn?: Turn) {
  const watch = useRef<{
    id: string;
    completedSteps: number;
    payment: boolean;
  } | null>(null);
  useEffect(() => {
    const pending = watch.current;
    if (!pending || turn?.id !== pending.id) return;
    const action = turn.steps.slice(pending.completedSteps).find((step) => {
      if (step.kind !== "action" || step.status !== "done") return false;
      return pending.payment
        ? step.name === "sign_off_claim"
        : step.name === "start_dispatch" || step.name === "send_back_claim";
    });
    if (action) {
      watch.current = null;
      notifyQueueChange(action.name === "send_back_claim");
    }
  }, [turn]);
  return watch;
}

export function CopilotSidebar({
  handler,
}: {
  readonly handler: SessionHandler;
}) {
  const [open, setOpen] = useState(
    () => localStorage.getItem(collapseKey) !== "true",
  );
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, showError] = useState("");
  const { history, resource, current, selected, choose } = useConversation(
    handler.handler_id,
  );
  const last = current?.turns.at(-1);
  const queueWatch = useQueueActionWatcher(last);
  const waiting = last?.status === "waiting";
  const loading = Boolean(selected && !current && !resource.error);
  const locked = busy || loading || last?.status === "working" || waiting;

  function selectConversation(id: string) {
    choose(id);
    setMessage("");
    showError("");
  }

  function toggle() {
    localStorage.setItem(collapseKey, String(open));
    setOpen(!open);
  }

  async function request(action: () => Promise<void>) {
    setBusy(true);
    showError("");
    try {
      await action();
      resource.refresh();
      history.refresh();
    } catch (problem) {
      showError(
        problem instanceof Error ? problem.message : "Copilot is unavailable.",
      );
    } finally {
      setBusy(false);
    }
  }

  function submit(text: string) {
    if (locked || !text.trim()) return;
    void request(async () => {
      const auth = await actionAuthorization();
      const id = current?.id ?? (await createConversation(auth)).id;
      const saved = await sendCopilot(
        conversationPath(id) + "/turns",
        { message: text.trim() },
        auth,
      );
      queueWatch.current = {
        id: saved.turn_id,
        completedSteps: 0,
        payment: false,
      };
      selectConversation(id);
    });
  }

  function confirm(turn: Turn, approved: boolean) {
    if (!current || !turn.confirmation) return;
    const id = turn.confirmation.id;
    void request(async () => {
      const auth = await actionAuthorization();
      const saved = await sendCopilot(
        conversationPath(current.id) + "/turns/" + turn.id + "/confirm",
        { confirmation_id: id, approved },
        auth,
      );
      if (approved)
        queueWatch.current = {
          id: saved.turn_id,
          completedSteps: turn.steps.length,
          payment: true,
        };
    });
  }

  if (!open)
    return (
      <button
        type="button"
        className="copilot-tab"
        aria-label="Open Copilot"
        onClick={toggle}
      >
        <Icon name="robot" />
      </button>
    );

  return (
    <aside className="copilot" aria-label="Copilot">
      <CopilotHeader
        selected={selected}
        conversations={history.data}
        historyError={history.error}
        disabled={busy}
        onCollapse={toggle}
        onChoose={selectConversation}
      />
      <Transcript
        name={handler.name}
        turns={current?.turns ?? []}
        loading={loading}
        locked={locked}
        busy={busy}
        submit={submit}
        confirm={confirm}
      />
      <Composer
        name={handler.name}
        message={message}
        locked={locked}
        waiting={waiting}
        error={error || resource.error}
        setMessage={setMessage}
        submit={submit}
      />
    </aside>
  );
}

function CopilotHeader({
  selected,
  conversations,
  historyError,
  disabled,
  onCollapse,
  onChoose,
}: {
  readonly selected: string;
  readonly conversations?: ConversationSummary[];
  readonly historyError: string;
  readonly disabled: boolean;
  readonly onCollapse: () => void;
  readonly onChoose: (id: string) => void;
}) {
  const historyId = "copilot-history-menu";
  return (
    <header className="copilot-header">
      <div className="copilot-title">
        <span className="copilot-mark">
          <Icon name="robot" />
        </span>
        <h2>Copilot</h2>
        <div className="copilot-toolbar">
          <button
            type="button"
            className="icon-button"
            aria-label="New chat"
            title="New chat"
            disabled={disabled}
            onClick={() => {
              onChoose("");
            }}
          >
            <Icon name="compose" />
          </button>
          <button
            type="button"
            className="icon-button"
            aria-label="Previous chats"
            title="Previous chats"
            popoverTarget={historyId}
            disabled={disabled}
          >
            <Icon name="history" />
          </button>
          <button
            type="button"
            className="icon-button"
            aria-label="Collapse Copilot"
            title="Collapse Copilot"
            onClick={onCollapse}
          >
            <Icon name="collapse" />
          </button>
        </div>
      </div>
      <div
        id={historyId}
        className="floating-menu copilot-history-menu"
        popover="auto"
        aria-label="Previous chats"
      >
        <h3>Previous chats</h3>
        {historyError && <p role="alert">{historyError}</p>}
        {!conversations && !historyError && <p>Loading chats…</p>}
        {conversations?.length === 0 && <p>No previous chats.</p>}
        {conversations?.map(({ id, title, updated_at }) => (
          <button
            key={id}
            type="button"
            className="history-option"
            aria-current={selected === id ? "true" : undefined}
            popoverTarget={historyId}
            popoverTargetAction="hide"
            disabled={disabled}
            onClick={() => {
              onChoose(id);
            }}
          >
            <span>{title ?? "Untitled chat"}</span>
            {updated_at && (
              <small>
                <time dateTime={updated_at}>{dateTime(updated_at)}</time>
              </small>
            )}
          </button>
        ))}
      </div>
    </header>
  );
}

function Transcript({
  name,
  turns,
  loading,
  locked,
  busy,
  submit,
  confirm,
}: {
  readonly name: string;
  readonly turns: Turn[];
  readonly loading: boolean;
  readonly locked: boolean;
  readonly busy: boolean;
  readonly submit: (text: string) => void;
  readonly confirm: (turn: Turn, approved: boolean) => void;
}) {
  const transcript = useRef<HTMLDivElement>(null);
  const last = turns.at(-1);
  const id = last?.id;
  const status = last?.status;
  const steps = last?.steps.length;
  useEffect(() => {
    if (transcript.current)
      transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [id, steps, status]);
  return (
    <div
      className="copilot-transcript"
      aria-label="Conversation"
      ref={transcript}
    >
      {loading && (
        <p className="copilot-loading" role="status">
          Loading conversation…
        </p>
      )}
      {!loading && !turns.length && (
        <div className="copilot-empty">
          <h3>Hello, {name.split(" ")[0]}.</h3>
          <p>
            Ask about the queue, a claim or policy wording. I can also start
            runs and help with claim actions using your permissions.
          </p>
          {suggestions.map((text) => (
            <button
              type="button"
              className="copilot-suggestion"
              disabled={locked}
              key={text}
              onClick={() => {
                submit(text);
              }}
            >
              <Icon name="sparkle" />
              <span>{text}</span>
            </button>
          ))}
        </div>
      )}
      {turns.map((turn) => (
        <CopilotRun
          key={turn.id}
          turn={turn}
          disabled={busy}
          onConfirm={confirm}
        />
      ))}
    </div>
  );
}

function Composer({
  name,
  message,
  locked,
  waiting,
  error,
  setMessage,
  submit,
}: {
  readonly name: string;
  readonly message: string;
  readonly locked: boolean;
  readonly waiting: boolean;
  readonly error: string;
  readonly setMessage: (text: string) => void;
  readonly submit: (text: string) => void;
}) {
  return (
    <footer className="copilot-composer">
      {error && (
        <p className="copilot-error" role="alert">
          {error}
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit(message);
        }}
      >
        <textarea
          aria-label="Ask the Copilot"
          placeholder={
            waiting ? "Answer the confirmation first" : "Ask the Copilot"
          }
          rows={1}
          maxLength={8000}
          value={message}
          disabled={locked}
          onChange={(event) => {
            setMessage(event.target.value);
          }}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              submit(message);
            }
          }}
        />
        <button
          type="submit"
          className="copilot-send"
          aria-label="Send message"
          disabled={locked || !message.trim()}
        >
          <Icon name="up" />
        </button>
      </form>
      <small>Signed in as {name}</small>
    </footer>
  );
}
