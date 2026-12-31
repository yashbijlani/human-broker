import { useEffect, useState } from "react";
import {
  api,
  getStoredUser,
  type DemoUserOption,
  type UserSummary,
} from "@/lib/api";
import { consumeAuthCallback } from "@/lib/supabaseAuth";

/** Restores the cookie-backed session on boot and keeps the demo account list. */
export function useAuthSession() {
  // Seed from the cached summary so returning users get the shell instantly;
  // boot revalidates with api.me() and clears the cache on 401.
  const [user, setUser] = useState<UserSummary | null>(() => getStoredUser());
  const [demoUsers, setDemoUsers] = useState<DemoUserOption[]>([]);
  const [initializing, setInitializing] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function boot() {
      try {
        // Never block the sign-in screen on a cold API or the demo list.
        api
          .getDemoUsers()
          .then((res) => {
            if (mounted) setDemoUsers(res.demo_users);
          })
          .catch(() => undefined);

        try {
          await consumeAuthCallback();
          setAuthError(null);
        } catch (err) {
          setAuthError(
            err instanceof Error ? err.message : "Google sign-in failed.",
          );
        }
        // Session is the httpOnly cookie: always revalidate it (apiFetch handles a
        // Supabase refresh-and-retry on 401 when that provider is configured).
        const meRes = await api.me();
        if (mounted) {
          setUser(meRes.user);
        }
      } catch (err) {
        const status = (err as { status?: number } | null)?.status;
        if (status === 401) {
          setUser(null);
          await api.logout();
        } else if (mounted) {
          // Transient failure (offline, 5xx, asleep worker): keep the stored session
          // and say so, instead of destroying it and forcing a fresh sign-in.
          setAuthError(
            err instanceof Error && err.message
              ? `Couldn\u2019t reach NameOne (${err.message}). Your session is saved \u2014 try again.`
              : "Couldn\u2019t reach NameOne. Your session is saved \u2014 try again.",
          );
        }
      } finally {
        if (mounted) {
          setInitializing(false);
        }
      }
    }
    void boot();
    return () => {
      mounted = false;
    };
  }, []);

  return { user, setUser, demoUsers, initializing, authError, setAuthError };
}
