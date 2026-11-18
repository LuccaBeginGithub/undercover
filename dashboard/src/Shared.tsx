import { statuses, type Status } from "./claims";
export function Badge({ status }: { readonly status: Status }) {
  return (
    <span className={"badge " + status}>
      <i className="dot" />
      {statuses[status]}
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
  return (
    <div className="notice" role="alert">
      {message}
      {retry && (
        <button className="text-button" onClick={retry}>
          Retry
        </button>
      )}
    </div>
  );
}
