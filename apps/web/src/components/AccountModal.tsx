import React, { useEffect, useState } from "react";
import { AlertTriangle, Bell, Camera, LogOut, Send, ShieldOff, UserX, X } from "lucide-react";
import { api, type UserSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Avatar } from "@/components/Avatar";

interface AccountModalProps {
  open: boolean;
  user: UserSummary;
  onClose: () => void;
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

export function AccountModal({ open, user, onClose, onSignOut, onDeleted }: AccountModalProps) {
  const [notifications, setNotifications] = useState(user.notifications_enabled ?? true);
  const [autoSend, setAutoSend] = useState(user.auto_send_outreach ?? false);
  const [avatarVersion, setAvatarVersion] = useState(user.avatar_version ?? 0);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const [blocks, setBlocks] = useState<
    Array<{ user_id: string; display_name: string; agent_handle: string }>
  >([]);
  const [confirmText, setConfirmText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setNotifications(user.notifications_enabled ?? true);
    setAutoSend(user.auto_send_outreach ?? false);
    setError(null);
    setNotice(null);
    setConfirmText("");
    if (open) {
      api
        .getBlocks()
        .then((res) => setBlocks(res.blocks))
        .catch(() => setBlocks([]));
    }
    setAvatarVersion(user.avatar_version ?? 0);
  }, [open, user.notifications_enabled, user.auto_send_outreach, user.avatar_version]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const toggleNotifications = async () => {
    const next = !notifications;
    setBusy(true);
    setError(null);
    try {
      await api.updatePreferences({ notifications_enabled: next });
      setNotifications(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update preferences");
    } finally {
      setBusy(false);
    }
  };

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

  const unblock = async (userId: string) => {
    setBusy(true);
    try {
      await api.unblockUser(userId);
      setBlocks((prev) => prev.filter((b) => b.user_id !== userId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to unblock");
    } finally {
      setBusy(false);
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 dark:bg-black/70 backdrop-blur-[1px] p-4">
      <div className="flex max-h-[calc(100dvh-2rem)] w-full max-w-md flex-col overflow-hidden rounded-lg border border-stone-200 bg-white shadow-xl">
        <div className="flex shrink-0 items-start justify-between border-b border-stone-200 px-5 py-3.5 bg-stone-50/70">
          <div>
            <h2 className="text-sm font-semibold text-stone-900">Account</h2>
            <p className="text-[11px] text-stone-500">
              {user.email} · {user.agent_name}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-stone-400 hover:bg-stone-200/60 hover:text-stone-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-5">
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
                <label className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-md border border-stone-200 px-2 text-[11px] text-stone-700 hover:bg-stone-50">
                  <Camera className="h-3.5 w-3.5" />
                  {avatarBusy ? "Working…" : "Upload"}
                  <input
                    type="file"
                    accept="image/jpeg,image/png"
                    className="hidden"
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
              <Bell className="mt-0.5 h-4 w-4 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">Email notifications</div>
                <p className="text-[11px] text-stone-500">
                  Get an email when an agent sends you an introduction request.
                </p>
              </div>
            </div>
            <Toggle
              checked={notifications}
              onChange={toggleNotifications}
              disabled={busy}
              label="Email notifications"
            />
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

          <div className="border-t border-stone-100 pt-3 space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-medium text-stone-900">
              <UserX className="h-3.5 w-3.5 text-stone-500" />
              Blocked people
            </div>
            {blocks.length === 0 ? (
              <p className="text-[11px] text-stone-500">
                No one is blocked. Blocking someone removes them from discovery and your inbox.
              </p>
            ) : (
              <ul className="space-y-1">
                {blocks.map((b) => (
                  <li
                    key={b.user_id}
                    className="flex items-center justify-between rounded border border-stone-200 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <span>
                      {b.display_name}{" "}
                      <span className="font-mono text-[11px] text-stone-400">
                        {b.agent_handle}
                      </span>
                    </span>
                    <button
                      type="button"
                      onClick={() => unblock(b.user_id)}
                      disabled={busy}
                      className="inline-flex items-center gap-1 text-[11px] text-stone-600 hover:text-stone-900 underline"
                    >
                      <ShieldOff className="h-3 w-3" />
                      Unblock
                    </button>
                  </li>
                ))}
              </ul>
            )}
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

        <div className="flex shrink-0 items-center justify-between border-t border-stone-200 px-5 py-3 pb-[calc(env(safe-area-inset-bottom)+0.75rem)] bg-stone-50 md:pb-3">
          <Button variant="ghost" size="sm" onClick={onSignOut}>
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </Button>
          <Button variant="secondary" size="sm" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </div>
  );
}
