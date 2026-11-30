import { useLocale } from "./i18n/locale";
import type { Outcome, Status } from "./claims";
export function Badge({
  tone,
  text,
}: {
  readonly tone: Status | Outcome | "no_decision";
  readonly text: string;
}) {
  return (
    <span className={"badge " + tone}>
      <i className="dot" aria-hidden="true" />
      {text}
    </span>
  );
}
export function Notice({
  message,
  retry,
}: {
  readonly message: string;
  readonly retry?: () => void;
}) {
  const { t, text } = useLocale();
  return (
    <div className="notice" role="alert">
      {text(message)}
      {retry && (
        <button className="text-button" onClick={retry}>
          {t("Retry")}
        </button>
      )}
    </div>
  );
}
