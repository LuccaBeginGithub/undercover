import { useEffect, useState } from "react";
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
) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      let result: T | undefined;
      try {
        result = await load();
        if (active) {
          setData(result);
          setError("");
        }
      } catch (e) {
        if (active)
          setError(
            e instanceof Error ? e.message : "Unable to reach UnderCover.",
          );
      } finally {
        const delay =
          typeof interval === "function" ? interval(result) : interval;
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
  }, [load, interval, revision]);
  return {
    data,
    error,
    setData,
    refresh: () => {
      setRevision((v) => v + 1);
    },
  };
}
