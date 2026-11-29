import { useCallback, useEffect, useState } from "react";
import { auth } from "./auth";

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  if (auth && !headers.has("Authorization")) {
    const { data } = await auth.getSession();
    if (data.session)
      headers.set("Authorization", `Bearer ${data.session.access_token}`);
  }
  const response = await fetch("/api/" + path, { ...options, headers });
  if (!response.ok) {
    const error: unknown = await response.json().catch(() => null);
    const detail =
      error && typeof error === "object" && "detail" in error
        ? error.detail
        : null;
    throw new Error(
      typeof detail === "string" ? detail : "The request failed. Try again.",
    );
  }
  return (await response.json()) as T;
}

export function useResource<T>(
  load: () => Promise<T>,
  interval: number | ((value?: T) => number) = 0,
  requestKey?: string,
) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => {
    setRevision((value) => value + 1);
  }, []);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    let lastResult: T | undefined;
    async function refresh() {
      try {
        lastResult = await load();
        if (active) {
          setData(lastResult);
          setError("");
        }
      } catch (e) {
        if (active)
          setError(
            e instanceof Error ? e.message : "Unable to reach UnderCover.",
          );
      } finally {
        const delay =
          typeof interval === "function" ? interval(lastResult) : interval;
        if (active && delay)
          timer = setTimeout(() => {
            void refresh();
          }, delay);
      }
    }
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [load, interval, revision, requestKey]);
  return {
    data,
    error,
    setData,
    refresh,
  };
}
