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
import "./copilot.css";

const collapseKey = "undercover.copilot.collapsed";
const suggestions = [
  "What needs a handler today?",
  "What is our approval limit?",
  "Explain the difference between the plans.",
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
      await sendCopilot(
        conversationPath(id) + "/turns",
        { message: text.trim() },
        auth,
      );
      selectConversation(id);
    });
  }

  function confirm(turn: Turn, approved: boolean) {
    if (!current || !turn.confirmation) return;
    const id = turn.confirmation.id;
    void request(async () => {
      const auth = await actionAuthorization();
      await sendCopilot(
        conversationPath(current.id) + "/turns/" + turn.id + "/confirm",
        { confirmation_id: id, approved },
        auth,
      );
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
        <span aria-hidden="true">✧</span>
      </button>
    );

  return (
    <aside className="copilot" aria-label="Copilot">
      <CopilotHeader
        selected={selected}
        conversations={history.data ?? []}
        disabled={busy}
        onCollapse={toggle}
        onChoose={selectConversation}
      />
      <Transcript
        name={handler.name}
        turns={current?.turns ?? []}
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
        error={error || resource.error || history.error}
        setMessage={setMessage}
        submit={submit}
      />
    </aside>
  );
}

function CopilotHeader({
  selected,
  conversations,
  disabled,
  onCollapse,
  onChoose,
}: {
  readonly selected: string;
  readonly conversations: ConversationSummary[];
  readonly disabled: boolean;
  readonly onCollapse: () => void;
  readonly onChoose: (id: string) => void;
}) {
  return (
    <header className="copilot-header">
      <div className="copilot-title">
        <span className="copilot-mark" aria-hidden="true">
          ✧
        </span>
        <h2>Copilot</h2>
        <button
          type="button"
          className="copilot-close"
          aria-label="Collapse Copilot"
          onClick={onCollapse}
        >
          −
        </button>
      </div>
      <div className="copilot-history">
        <button
          type="button"
          className="copilot-secondary"
          disabled={disabled}
          onClick={() => {
            onChoose("");
          }}
        >
          New conversation
        </button>
        <select
          aria-label="Previous conversations"
          value={selected}
          disabled={disabled}
          onChange={(event) => {
            onChoose(event.target.value);
          }}
        >
          <option value="" disabled>
            Previous conversations
          </option>
          {conversations.map(({ id, title }) => (
            <option key={id} value={id}>
              {title ?? "New conversation"}
            </option>
          ))}
        </select>
      </div>
    </header>
  );
}

function Transcript({
  name,
  turns,
  locked,
  busy,
  submit,
  confirm,
}: {
  readonly name: string;
  readonly turns: Turn[];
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
      {!turns.length && (
        <div className="copilot-empty">
          <h3>Hi, {name.split(" ")[0]}</h3>
          <p>How can I help with your claims?</p>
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
              {text}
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
          rows={2}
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
          ↑
        </button>
      </form>
      <small>Signed in as {name}</small>
    </footer>
  );
}
