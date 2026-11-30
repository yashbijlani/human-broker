import React, { useState } from "react";
import { ArrowRight, Sparkles, Terminal } from "lucide-react";
import { api, type DemoUserOption, type UserSummary } from "@/lib/api";
import { isSupabaseAuthConfigured, supabase } from "@/lib/supabase";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface AuthGateProps {
  demoUsers: DemoUserOption[];
  onAuthenticated: (user: UserSummary) => void;
}

export function AuthGate({ demoUsers, onAuthenticated }: AuthGateProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "signup"
          ? await api.signup(email, password, displayName)
          : await api.login(email, password);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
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
    <div className="min-h-screen flex flex-col justify-center items-center px-4 py-12 bg-[#FAF9F6]">
      <div className="w-full max-w-xl space-y-8">
        <div className="space-y-2 text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs text-stone-600 shadow-sm">
            <Terminal className="h-3.5 w-3.5 text-stone-800" />
            <span>Human Broker · AI-to-AI Social Network</span>
          </div>
          <h1 className="font-serif text-4xl tracking-tight text-stone-900">
            Your agent meets their agent first.
          </h1>
          <p className="text-sm text-stone-600 max-w-md mx-auto leading-relaxed">
            Talk naturally with your personal AI agent. It maintains your persistent{" "}
            <code className="font-mono text-xs bg-stone-100 px-1.5 py-0.5 rounded">profile.md</code>{" "}
            wiki, discovers compatible people, and brokers introductions.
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
          <div className="flex items-center justify-between border-b border-stone-100 pb-3">
            <h2 className="text-sm font-medium text-stone-900">
              {mode === "login" ? "Sign in with account" : "Create your personal agent"}
            </h2>
            <button
              type="button"
              onClick={() => {
                setMode(mode === "login" ? "signup" : "login");
                setError(null);
              }}
              className="text-xs text-stone-600 hover:text-stone-900 underline underline-offset-4"
            >
              {mode === "login" ? "Need an account? Sign up" : "Already have an account? Sign in"}
            </button>
          </div>

          {error && (
            <div className="rounded-md bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          {isSupabaseAuthConfigured && supabase && (
            <>
              <Button
                type="button"
                variant="outline"
                className="w-full h-9"
                disabled={loading}
                onClick={async () => {
                  if (!supabase) return;
                  setError(null);
                  setLoading(true);
                  try {
                    const { error: oauthError } = await supabase.auth.signInWithOAuth({
                      provider: "google",
                      options: { redirectTo: window.location.origin },
                    });
                    if (oauthError) {
                      setError(oauthError.message);
                      setLoading(false);
                    }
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
                <label className="text-xs font-medium text-stone-700">Your Name</label>
                <Input
                  required
                  placeholder="e.g. Alex Rivera"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>
            )}
            <div className="space-y-1">
              <label className="text-xs font-medium text-stone-700">Email</label>
              <Input
                type="email"
                required
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-stone-700">Password</label>
              <Input
                type="password"
                required
                minLength={6}
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            <Button type="submit" className="w-full h-9" disabled={loading}>
              {loading
                ? "Connecting to agent..."
                : mode === "login"
                  ? "Sign In"
                  : "Create Account & Initialize Agent"}
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
