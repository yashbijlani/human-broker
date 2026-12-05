import React, { useState } from "react";
import { CalendarDays, KeyRound, X } from "lucide-react";

import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

function Backdrop({ children, onClose }: { children: React.ReactNode; onClose?: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px] dark:bg-black/70"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="w-full max-w-md rounded-xl border border-stone-200 bg-white p-5 shadow-xl"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        {children}
      </div>
    </div>
  );
}

export function ResetPasswordDialog({
  token,
  onClose,
}: {
  token: string;
  onClose: () => void;
}) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reset the password");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Backdrop onClose={done ? undefined : onClose}>
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-stone-600" />
          <h2 className="text-[15px] font-semibold">Set a new password</h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-700"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      {done ? (
        <div className="mt-4 space-y-3">
          <p className="text-[13px] text-stone-600">
            Password updated. Sign in with the new one.
          </p>
          <Button size="sm" onClick={onClose}>
            Close
          </Button>
        </div>
      ) : (
        <form onSubmit={submit} className="mt-4 space-y-3">
          <Input
            type="password"
            required
            minLength={10}
            placeholder="At least 10 characters"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoFocus
          />
          {error && <p className="text-[12px] text-rose-700 dark:text-rose-300">{error}</p>}
          <Button type="submit" size="sm" disabled={busy}>
            {busy ? "Saving…" : "Save password"}
          </Button>
        </form>
      )}
    </Backdrop>
  );
}

export function AgeAttestationDialog({
  onConfirmed,
}: {
  onConfirmed: () => void;
}) {
  const [dob, setDob] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.attestAge(dob);
      onConfirmed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm your age");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Backdrop>
      <div className="flex items-center gap-2">
        <CalendarDays className="h-4 w-4 text-stone-600" />
        <h2 className="text-[15px] font-semibold">Confirm your age</h2>
      </div>
      <p className="mt-2 text-[13px] leading-relaxed text-stone-600">
        Human Broker is for adults. We keep only your date of birth, and never show it to
        anyone.
      </p>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <Input
          type="date"
          required
          max={new Date().toISOString().slice(0, 10)}
          value={dob}
          onChange={(event) => setDob(event.target.value)}
          autoFocus
        />
        {error && <p className="text-[12px] text-rose-700 dark:text-rose-300">{error}</p>}
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Saving…" : "Confirm"}
        </Button>
      </form>
    </Backdrop>
  );
}
