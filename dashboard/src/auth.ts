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
