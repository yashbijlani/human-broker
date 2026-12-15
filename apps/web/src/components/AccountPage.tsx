import React, { useEffect, useState } from "react";
import { AlertTriangle, Briefcase, Camera, Heart, LogOut, Send, UserX } from "lucide-react";
import { api, type UserSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Avatar } from "@/components/Avatar";

interface AccountPageProps {
  user: UserSummary;
  onSignOut: () => void;
  onDeleted: () => void;
}

function Toggle({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onChange}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
        checked ? "bg-stone-900" : "bg-stone-300"
      }`}
    >
      <span
        className="absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all"
        style={{ left: checked ? "1.125rem" : "0.125rem" }}
      />
    </button>
  );
}

export function AccountPage({ user, onSignOut, onDeleted }: AccountPageProps) {
  const [autoSend, setAutoSend] = useState(user.auto_send_outreach ?? false);
  const [recruiterOpen, setRecruiterOpen] = useState(user.open_to_recruiter_contact ?? false);
  const [datingOpen, setDatingOpen] = useState(user.dating_open ?? false);
  const [avatarVersion, setAvatarVersion] = useState(user.avatar_version ?? 0);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setAutoSend(user.auto_send_outreach ?? false);
    setRecruiterOpen(user.open_to_recruiter_contact ?? false);
    setDatingOpen(user.dating_open ?? false);
    setError(null);
    setNotice(null);
    setConfirmText("");
    setAvatarVersion(user.avatar_version ?? 0);
  }, [user.auto_send_outreach, user.avatar_version]);

  const toggleAutoSend = async () => {
    const next = !autoSend;
    setBusy(true);
    setError(null);
    try {
      await api.updatePreferences({ auto_send_outreach: next });
      setAutoSend(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update preferences");
    } finally {
      setBusy(false);
    }
  };

  const toggleRecruiter = async () => {
    const next = !recruiterOpen;
    setBusy(true);
    setError(null);
    try {
      await api.updatePreferences({ open_to_recruiter_contact: next });
      setRecruiterOpen(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update preferences");
    } finally {
      setBusy(false);
    }
  };

  const toggleDating = async () => {
    const next = !datingOpen;
    setBusy(true);
    setError(null);
    try {
      await api.updatePreferences({ dating_open: next });
      setDatingOpen(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update preferences");
    } finally {
      setBusy(false);
    }
  };

  const uploadAvatar = async (file: File) => {
    setAvatarBusy(true);
    setError(null);
    try {
      const res = await api.uploadAvatar(file);
      setAvatarVersion(res.avatar_version);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setAvatarBusy(false);
    }
  };

  const removeAvatar = async () => {
    setAvatarBusy(true);
    setError(null);
    try {
      const res = await api.removeAvatar();
      setAvatarVersion(res.avatar_version);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove the picture");
    } finally {
      setAvatarBusy(false);
    }
  };

  const deleteAccount = async () => {
    if (confirmText !== "DELETE") return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteAccount();
      onDeleted();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deletion failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-xl flex-col gap-4 px-4 py-6">
        <div>
          <h1 className="text-base font-semibold text-stone-900">Account</h1>
          <p className="mt-0.5 text-[11px] text-stone-500">
            {user.email}
          </p>
        </div>

        <div className="space-y-4">
          {error && (
            <div className="rounded bg-rose-50 border border-rose-200 dark:border-rose-900/70 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}
          {notice && (
            <div className="rounded bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/70 px-3 py-2 text-xs text-emerald-800 dark:text-emerald-300">
              {notice}
            </div>
          )}

          <div className="flex items-center gap-3">
            <Avatar
              name={user.display_name}
              userId={user.id}
              version={avatarVersion}
              className="h-12 w-12 text-base"
            />
            <div className="min-w-0">
              <div className="text-xs font-medium text-stone-900">Profile picture</div>
              <p className="text-[11px] text-stone-500">
                Shown wherever your name appears. Downscaled to 320px on upload.
              </p>
              <div className="mt-1.5 flex items-center gap-2">
                <label className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-md border border-stone-200 px-2 text-[11px] text-stone-700 hover:bg-stone-50 focus-within:ring-2 focus-within:ring-stone-400">
                  <Camera className="h-3.5 w-3.5" />
                  {avatarBusy ? "Working…" : "Upload"}
                  <input
                    className="sr-only"
                    type="file"
                    accept="image/jpeg,image/png"
                    disabled={avatarBusy}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) void uploadAvatar(file);
                    }}
                  />
                </label>
                {avatarVersion > 0 && (
                  <button
                    type="button"
                    onClick={removeAvatar}
                    disabled={avatarBusy}
                    className="text-[11px] text-stone-500 underline hover:text-stone-800"
                  >
                    Remove
                  </button>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-stone-100 pt-3">
            <div className="flex items-start gap-2">
              <Send className="mt-0.5 h-4 w-4 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">
                  Send introductions without asking
                </div>
                <p className="text-[11px] text-stone-500">
                  Off: your agent shows you who it picked and waits. On: it sends as soon as
                  you ask it to find people.
                </p>
              </div>
            </div>
            <Toggle
              checked={autoSend}
              onChange={toggleAutoSend}
              disabled={busy}
              label="Send introductions without asking"
            />
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-stone-100 pt-3">
            <div className="flex items-start gap-2">
              <Briefcase className="mt-0.5 h-4 w-4 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">
                  Open to recruiter contact
                </div>
                <p className="text-[11px] text-stone-500">
                  Off: people hiring can&apos;t reach you through their agents. On: your
                  agent can receive recruiter introductions matched to your profile.
                </p>
              </div>
            </div>
            <Toggle
              checked={recruiterOpen}
              onChange={toggleRecruiter}
              disabled={busy}
              label="Open to recruiter contact"
            />
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-stone-100 pt-3">
            <div className="flex items-start gap-2">
              <Heart className="mt-0.5 h-4 w-4 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">
                  Open to dating introductions
                </div>
                <p className="text-[11px] text-stone-500">
                  Off: nobody&apos;s agent can send you a dating introduction. On: your
                  agent evaluates dating introductions against your preferences.
                </p>
              </div>
            </div>
            <Toggle
              checked={datingOpen}
              onChange={toggleDating}
              disabled={busy}
              label="Open to dating introductions"
            />
          </div>

          <div className="rounded-md border border-rose-200 dark:border-rose-900/70 bg-rose-50/50 dark:bg-rose-950/40 p-3.5 space-y-2">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 text-rose-700" />
              <div>
                <div className="text-xs font-medium text-rose-900 dark:text-rose-200">Delete account</div>
                <p className="text-[11px] text-rose-800/80 dark:text-rose-300/90">
                  Permanently removes your profile, conversations and requests. Type DELETE to confirm.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Input
                aria-label="Type DELETE to confirm account deletion"
                value={confirmText}
                onChange={(e) => setConfirmText(e.target.value)}
                placeholder="DELETE"
                className="h-9 font-mono text-[16px] sm:h-8 sm:text-xs"
              />
              <Button
                variant="danger"
                size="sm"
                disabled={busy || confirmText !== "DELETE"}
                onClick={deleteAccount}
              >
                Delete
              </Button>
            </div>
          </div>
        </div>

        <div className="flex items-center border-t border-stone-200 pt-4">
          <Button variant="ghost" size="sm" onClick={onSignOut}>
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </Button>
        </div>
      </div>
    </div>
  );
}
