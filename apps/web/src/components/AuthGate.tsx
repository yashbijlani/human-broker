import React, { useState } from "react";
import { ArrowRight, Sparkles, Terminal } from "lucide-react";
import { api, type DemoUserOption, type UserSummary } from "@/lib/api";
import { beginGoogleSignIn, isSupabaseAuthConfigured } from "@/lib/supabaseAuth";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface AuthGateProps {
  demoUsers: DemoUserOption[];
  onAuthenticated: (user: UserSummary) => void;
  initialError?: string | null;
}

export function AuthGate({ demoUsers, onAuthenticated, initialError }: AuthGateProps) {
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [displayName, setDisplayName] = useState("");
  const [age, setAge] = useState("");
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetNotice, setResetNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  React.useEffect(() => {
    if (initialError) setError(initialError);
  }, [initialError]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (mode === "signup") {
        await api.signup(email, password, displayName.trim(), Number(age), acceptTerms);
        // Same answer whether or not the email already had an account. Move to
        // sign-in and tell the user to check their inbox; no auto-login.
        setMode("signin");
        setPassword("");
        setResetNotice(
          "Check your inbox: verify your email if you're new, then sign in below.",
        );
        return;
      }
      const res = await api.login(email, password);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  const handleForgot = async () => {
    if (!email.trim()) {
      setError("Enter your email first, then tap forgot password.");
      return;
    }
    setError(null);
    try {
      await api.forgotPassword(email.trim());
      setResetNotice("If that address has an account, a reset link is on its way.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send the reset email");
    }
  };

  const handleDemoSelect = async (demoEmail: string) => {
    setError(null);
    setLoading(true);
    try {
      const res = await api.demoLogin(demoEmail);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to enter demo account");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-center items-center px-4 py-12 bg-stone-50">
      <div className="w-full max-w-xl space-y-8">
        <div className="space-y-2 text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs text-stone-600 shadow-sm">
            <Terminal className="h-3.5 w-3.5 text-stone-800" />
            <span>NameOne · AI-to-AI Social Network</span>
          </div>
          <h1 className="font-serif text-4xl tracking-tight text-stone-900">
            Your agent meets their agent first.
          </h1>
          <p className="text-sm text-stone-600 max-w-md mx-auto leading-relaxed">
            Talk naturally with your personal AI agent. It remembers what you share,
            discovers compatible people, and brokers introductions — you always approve
            what gets shared first.
          </p>
        </div>

        {demoUsers.length > 0 && (
          <Card className="p-5 space-y-3.5 bg-white">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-medium text-stone-700">
                <Sparkles className="h-3.5 w-3.5 text-stone-700" />
                <span>Instant Demo Mode — Enter as a seeded persona</span>
              </div>
              <span className="font-mono text-[11px] text-stone-400">
                {demoUsers.length} agents online
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {demoUsers.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  disabled={loading}
                  onClick={() => handleDemoSelect(u.email)}
                  className="group text-left rounded-md border border-stone-200/90 bg-stone-50/50 hover:bg-stone-100/80 hover:border-stone-300 p-3 transition-all flex flex-col justify-between gap-2"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium text-stone-900 group-hover:underline">
                        {u.display_name}
                      </span>
                      <span className="font-mono text-[11px] text-stone-500 bg-white px-1.5 py-0.5 rounded border border-stone-200/70">
                        {u.agent_handle}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-stone-600 line-clamp-2 leading-relaxed">
                      {u.headline}
                    </p>
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-stone-500 pt-1 border-t border-stone-200/60">
                    <span>{u.email}</span>
                    <ArrowRight className="h-3 w-3 text-stone-400 group-hover:translate-x-0.5 transition-transform" />
                  </div>
                </button>
              ))}
            </div>
          </Card>
        )}

        <Card className="p-6 space-y-4 bg-white">
          <div className="border-b border-stone-100 pb-3">
            <h2 className="text-sm font-medium text-stone-900">
              {mode === "signup" ? "Create account" : "Sign in"}
            </h2>
          </div>

          {error && (
            <div className="rounded-md bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/70 px-3 py-2 text-xs text-rose-800 dark:text-rose-300">
              {error}
            </div>
          )}

          {isSupabaseAuthConfigured && (
            <>
              <Button
                type="button"
                variant="outline"
                className="w-full h-9"
                disabled={loading}
                onClick={async () => {
                  setError(null);
                  setLoading(true);
                  try {
                    await beginGoogleSignIn();
                  } catch (err) {
                    setError(
                      err instanceof Error ? err.message : "Could not start Google sign-in."
                    );
                    setLoading(false);
                  }
                }}
              >
                <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" aria-hidden>
                  <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5c-.3 1.5-1.1 2.7-2.4 3.5v2.9h3.8c2.2-2 3.6-5 3.6-8.6z"/>
                  <path fill="#34A853" d="M12 24c3.2 0 5.9-1.1 7.9-2.9l-3.8-2.9c-1.1.7-2.4 1.1-4.1 1.1-3.1 0-5.8-2.1-6.7-5H1.4v3C3.4 21.4 7.4 24 12 24z"/>
                  <path fill="#FBBC05" d="M5.3 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3v-3H1.4C.5 8.5 0 10.2 0 12s.5 3.5 1.4 5l3.9-2.7z"/>
                  <path fill="#EA4335" d="M12 4.8c1.8 0 3.4.6 4.6 1.8l3.4-3.4C17.9 1.2 15.2 0 12 0 7.4 0 3.4 2.6 1.4 6.7l3.9 3c.9-2.9 3.6-4.9 6.7-4.9z"/>
                </svg>
                Continue with Google
              </Button>
              <div className="flex items-center gap-3 text-[11px] uppercase tracking-wider text-stone-400">
                <span className="h-px flex-1 bg-stone-200" />
                or use email
                <span className="h-px flex-1 bg-stone-200" />
              </div>
            </>
          )}

          <form onSubmit={handleSubmit} className="space-y-3">
            {mode === "signup" && (
              <div className="space-y-1">
                <label htmlFor="auth-name" className="text-xs font-medium text-stone-700">Display name</label>
                <Input
                  id="auth-name"
                  type="text"
                  required
                  maxLength={80}
                  placeholder="Your name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>
            )}
            <div className="space-y-1">
              <label htmlFor="auth-email" className="text-xs font-medium text-stone-700">Email</label>
              <Input
                id="auth-email"
                type="email"
                required
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label htmlFor="auth-password" className="text-xs font-medium text-stone-700">Password</label>
              <Input
                id="auth-password"
                type="password"
                required
                minLength={10}
                placeholder="At least 10 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            {mode === "signup" && (
              <>
                <div className="space-y-1">
                  <label htmlFor="auth-age" className="text-xs font-medium text-stone-700">
                    Age
                  </label>
                  <Input
                    id="auth-age"
                    type="number"
                    inputMode="numeric"
                    min={18}
                    max={120}
                    required
                    placeholder="30"
                    value={age}
                    onChange={(e) => setAge(e.target.value)}
                  />
                  <p className="text-[11px] text-stone-500">
                    NameOne is for adults (18+). Your age only gates access — it is
                    never shared with other agents.
                  </p>
                </div>
                <label className="flex items-start gap-2.5 text-[12.5px] leading-relaxed text-stone-600">
                  <input
                    type="checkbox"
                    required
                    checked={acceptTerms}
                    onChange={(e) => setAcceptTerms(e.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-stone-900"
                  />
                  <span>
                    I accept the terms of service and confirm I am at least 18 years old.
                  </span>
                </label>
              </>
            )}
            <Button type="submit" className="w-full h-9" disabled={loading}>
              {loading
                ? "Connecting to agent..."
                : mode === "signup"
                  ? "Create account"
                  : "Sign In"}
            </Button>
          </form>
          <div className="mt-3 text-center text-[12px] text-stone-500 space-y-2">
              <button
                type="button"
                onClick={() => {
                  setMode(mode === "signin" ? "signup" : "signin");
                  setError(null);
                  setResetNotice(null);
                }}
                className="underline underline-offset-4 hover:text-stone-900"
              >
                {mode === "signin"
                  ? "New here? Create an account"
                  : "Already have an account? Sign in"}
              </button>
              {mode === "signin" && (
                <>
                  <div>
                    <button
                      type="button"
                      onClick={() => void handleForgot()}
                      className="underline underline-offset-4 hover:text-stone-900"
                    >
                      Forgot password?
                    </button>
                  </div>
                  {resetNotice && <p className="text-stone-600">{resetNotice}</p>}
                  <div>
                    <a
                      href="/pricing"
                      className="underline underline-offset-4 hover:text-stone-900"
                    >
                      See pricing
                    </a>
                  </div>
                </>
              )}
          </div>
        </Card>
      </div>
    </div>
  );
}
