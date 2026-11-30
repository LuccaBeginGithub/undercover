import { useLocale } from "./i18n/locale";
import { useEffect, useRef, type ReactNode } from "react";

export function ChangeDialog({
  title,
  confirm,
  cancel,
  children,
  disabled,
}: {
  readonly title: string;
  readonly confirm: () => void;
  readonly cancel: () => void;
  readonly children: ReactNode;
  readonly disabled?: boolean;
}) {
  const { t } = useLocale();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={cancel}>
      <h2>{title}</h2>
      {children}
      <div className="queue-actions">
        <button type="button" className="secondary" onClick={cancel}>
          {t("Cancel")}
        </button>
        <button
          type="button"
          className="primary"
          disabled={disabled}
          onClick={confirm}
        >
          {t("Confirm")}
        </button>
      </div>
    </dialog>
  );
}
