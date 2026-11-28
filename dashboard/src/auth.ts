import { createClient } from "@supabase/supabase-js";
import { createContext, useContext } from "react";

export interface SessionHandler {
  handler_id: string;
  name: string;
  email: string;
  can_approve_over_limit: boolean;
}

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;

export const auth = url && key ? createClient(url, key).auth : null;
export const HandlerContext = createContext<SessionHandler | null>(null);

export function useHandler() {
  return useContext(HandlerContext);
}

const renewWithinSeconds = 20 * 60;

export async function actionAuthorization() {
  if (!auth) throw new Error("Handler sign-in is unavailable.");
  const { data, error } = await auth.getSession();
  if (error || !data.session) throw new Error("Sign in to continue.");
  const remaining = (data.session.expires_at ?? 0) - Date.now() / 1000;
  if (remaining >= renewWithinSeconds)
    return "Bearer " + data.session.access_token;
  const refreshed = await auth.refreshSession();
  if (refreshed.error || !refreshed.data.session)
    throw new Error("Your session expired. Sign in to continue.");
  return "Bearer " + refreshed.data.session.access_token;
}
