import React, { useEffect, useState } from "react";
import { Briefcase, Camera, Bell, Eye, Heart, LogOut, UserX } from "lucide-react";
import { api, type ResumeFacts, type SavedSearchItem, type UserSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Avatar } from "@/components/Avatar";
import { GoalsChecklist } from "@/components/GoalsChecklist";

interface AccountPageProps {
  user: UserSummary;
  onSignOut: () => void;
  onDeleted: () => void;
}

function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length) as Uint8Array<ArrayBuffer>;
  for (let i = 0; i < rawData.length; i++) outputArray[i] = rawData.charCodeAt(i);
  return outputArray;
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
  const [recruiterOpen, setRecruiterOpen] = useState(user.open_to_recruiter_contact ?? false);
  const [datingOpen, setDatingOpen] = useState(user.dating_open ?? false);
  const [avatarVersion, setAvatarVersion] = useState(user.avatar_version ?? 0);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [deletePassword, setDeletePassword] = useState("");
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [billingNotice, setBillingNotice] = useState<string | null>(null);
  const [viewers, setViewers] = useState<
    { user_id: string; display_name: string; agent_handle: string; times_found: number; last_seen_at: string | null }[]
  >([]);
  const [resumeBusy, setResumeBusy] = useState(false);
  const [resumeSummary, setResumeSummary] = useState<string | null>(null);
  const [resumePreview, setResumePreview] = useState<ResumeFacts | null>(null);
  const [resumeSkillsText, setResumeSkillsText] = useState("");
  const [savedSearches, setSavedSearches] = useState<SavedSearchItem[]>([]);
  const [savedQuery, setSavedQuery] = useState("");
  const [savedBusy, setSavedBusy] = useState(false);
  const [pushBusy, setPushBusy] = useState(false);
  const [pushEnabled, setPushEnabled] = useState(false);
  const [pushSupported, setPushSupported] = useState(false);
  const [visibilityTitles, setVisibilityTitles] = useState<string[]>([]);
  const [hiddenSections, setHiddenSections] = useState<string[]>([]);
  const [visibilitySaving, setVisibilitySaving] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .whoFoundMe()
      .then((r) => {
        if (alive) setViewers(r.viewers);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    api
      .listSavedSearches()
      .then((rows) => {
        if (alive) setSavedSearches(rows);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [user.id]);

  useEffect(() => {
    setRecruiterOpen(user.open_to_recruiter_contact ?? false);
    setDatingOpen(user.dating_open ?? false);
    setError(null);
    setNotice(null);
    setConfirmText("");
    setDeletePassword("");
    setShowDeleteConfirm(false);
    setResumeSummary(null);
    setResumePreview(null);
    setResumeSkillsText("");
    setAvatarVersion(user.avatar_version ?? 0);
  }, [user.avatar_version]);

    useEffect(() => {
    let alive = true;
    api
      .getProfile()
      .then((p) => {
        if (!alive) return;
        setVisibilityTitles(p.section_titles ?? []);
        setHiddenSections(p.hidden_sections ?? []);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const toggleVisibility = async (title: string) => {
    const previous = hiddenSections;
    const next = previous.includes(title)
      ? previous.filter((t) => t !== title)
      : [...previous, title];
    setHiddenSections(next);
    setVisibilitySaving(true);
    try {
      const updated = await api.updateVisibility(next);
      setHiddenSections(updated.hidden_sections ?? next);
    } catch {
      setHiddenSections(previous);
      setError("Couldn't update who sees what. Please try again.");
    } finally {
      setVisibilitySaving(false);
    }
  };

useEffect(() => {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
  setPushSupported(true);
  let alive = true;
  navigator.serviceWorker.ready
    .then((registration) => registration.pushManager.getSubscription())
    .then((subscription) => {
      if (alive) setPushEnabled(Boolean(subscription));
    })
    .catch(() => {});
  return () => {
    alive = false;
  };
}, []);

const togglePush = async () => {
  if (pushBusy) return;
  setPushBusy(true);
  try {
    const registration = await navigator.serviceWorker.ready;
    if (pushEnabled) {
      const subscription = await registration.pushManager.getSubscription();
      if (subscription) {
        await api.unsubscribePush(subscription.endpoint);
        await subscription.unsubscribe();
      }
      setPushEnabled(false);
    } else {
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setError("Browser notifications were not allowed. You can enable them in your browser settings.");
        return;
      }
      const { public_key } = await api.getVapidPublicKey();
      if (!public_key) {
        setError("Browser notifications are not available yet.");
        return;
      }
      const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(public_key),
      });
      await api.subscribePush(
        subscription.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } },
      );
      setPushEnabled(true);
    }
  } catch {
    setError("Could not update browser notifications. Please try again.");
  } finally {
    setPushBusy(false);
  }
};

const createSavedSearch = async () => {
    const text = savedQuery.trim();
    if (!text) return;
    setSavedBusy(true);
    setError(null);
    try {
      const created = await api.createSavedSearch(text);
      setSavedSearches((prev) => [created, ...prev]);
      setSavedQuery("");
      setNotice("Saved. I'll email you when new people match.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save that search");
    } finally {
      setSavedBusy(false);
    }
  };

  const toggleSavedAlerts = async (item: SavedSearchItem) => {
    try {
      const updated = await api.updateSavedSearch(item.id, {
        alerts_enabled: !item.alerts_enabled,
      });
      setSavedSearches((prev) => prev.map((s) => (s.id === item.id ? updated : s)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update alerts");
    }
  };

  const runSavedSearch = async (item: SavedSearchItem) => {
    setSavedBusy(true);
    setError(null);
    try {
      const res = await api.runSavedSearch(item.id);
      if (res.profile_incomplete) setNotice("Complete your profile first, then run it again.");
      else if (res.quota_exceeded) setNotice("You've reached today's search limit.");
      else setNotice(`${res.candidates.length} matches for “${item.name}” (${res.new_matches.length} new).`);
      const rows = await api.listSavedSearches();
      setSavedSearches(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not run that search");
    } finally {
      setSavedBusy(false);
    }
  };

  const deleteSavedSearch = async (item: SavedSearchItem) => {
    try {
      await api.deleteSavedSearch(item.id);
      setSavedSearches((prev) => prev.filter((s) => s.id !== item.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove that search");
    }
  };

  const previewResumeFile = async (file: File) => {
    setResumeBusy(true);
    setError(null);
    try {
      const res = await api.previewResumeFile(file);
      setResumePreview(res.facts);
      setResumeSkillsText((res.facts.skills ?? []).join(", "));
      setResumeSummary(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to read that resume file");
    } finally {
      setResumeBusy(false);
    }
  };

  const confirmResumeImport = async () => {
    if (!resumePreview) return;
    setResumeBusy(true);
    setError(null);
    try {
      const payload = await api.confirmResumeImport({
        ...resumePreview,
        skills: resumeSkillsText.split(",").map((s) => s.trim()).filter(Boolean),
      });
      const t = payload.typed;
      const bits = [
        t?.primary_role,
        t?.seniority,
        t?.years_experience != null ? `${t.years_experience} years' experience` : null,
        t?.remote_preference,
        payload.location || null,
      ].filter(Boolean);
      setResumeSummary(
        bits.length
          ? `Saved — ${bits.join(" · ")}. Correct anything by telling your agent.`
          : "Saved. Tell your agent anything it should know about your experience.",
      );
      setResumePreview(null);
      setResumeSkillsText("");
      setNotice("Resume details saved to your profile.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save resume details");
    } finally {
      setResumeBusy(false);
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

  const openCheckout = async (plan: string) => {
    setBillingNotice(null);
    try {
      const cfg = await api.getBillingConfig();
      const priceId = cfg.prices[plan]?.monthly;
      if (!cfg.client_token || !priceId) {
        setBillingNotice("Checkout isn't configured yet — check back soon.");
        return;
      }
      const w = window as unknown as { Paddle?: any };
      if (!w.Paddle) {
        await new Promise<void>((resolve, reject) => {
          const s = document.createElement("script");
          s.src = "https://cdn.paddlejs.com/paddle/paddle.js";
          s.onload = () => resolve();
          s.onerror = () => reject(new Error("Paddle.js failed to load"));
          document.head.appendChild(s);
        });
      }
      const paddle = (window as unknown as { Paddle: any }).Paddle;
      paddle.Initialize({ token: cfg.client_token });
      paddle.Checkout.open({
        items: [{ priceId, quantity: 1 }],
        customData: { user_id: user.id },
      });
    } catch (err) {
      setBillingNotice(
        err instanceof Error ? err.message : "Checkout couldn't open — try again",
      );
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
      await api.deleteAccount(deletePassword || undefined);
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
            <div className="rounded bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/70 px-3 py-2 text-xs text-rose-800 dark:text-rose-300">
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

          <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="flex items-start gap-2">
              <Briefcase className="mt-0.5 h-4 w-4 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">Resume</div>
                <p className="text-[11px] text-stone-500">
                  Looking for a job? Upload your resume file and I&apos;ll pick out
                  your role, skills, and experience for recruiters.
                </p>
              </div>
            </div>
            {resumeSummary && (
              <p className="text-[11px] text-stone-500">{resumeSummary}</p>
            )}
            <div className="space-y-2 border-t border-stone-100 pt-2.5">
              <p className="text-[11px] text-stone-500">
                Upload a resume file (PDF, DOCX, or TXT, up to 3 MB). We&apos;ll
                show you what we picked out — nothing is saved until you confirm.
                Only the extracted details are stored, never the file itself.
              </p>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                disabled={resumeBusy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void previewResumeFile(f);
                  e.target.value = "";
                }}
                className="block w-full text-xs text-stone-600 file:mr-2 file:rounded-md file:border file:border-stone-300 file:bg-stone-50 file:px-2.5 file:py-1.5 file:text-xs file:text-stone-900 disabled:opacity-50"
              />
              {resumePreview && (
                <div className="space-y-2 rounded-md border border-stone-200 bg-stone-50 p-3">
                  <p className="text-xs font-medium text-stone-900">Check these details</p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Role
                      <Input
                        value={resumePreview.primary_role ?? ""}
                        onChange={(e) => setResumePreview({ ...resumePreview, primary_role: e.target.value })}
                        placeholder="e.g. Senior Rust engineer"
                      />
                    </label>
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Seniority
                      <select
                        value={resumePreview.seniority ?? ""}
                        onChange={(e) => setResumePreview({ ...resumePreview, seniority: e.target.value || null })}
                        className="w-full rounded-md border border-stone-200 bg-stone-50 px-2 py-1.5 text-xs text-stone-900"
                      >
                        <option value="">Not sure</option>
                        <option value="junior">Junior</option>
                        <option value="mid">Mid-level</option>
                        <option value="senior">Senior</option>
                        <option value="staff">Staff+</option>
                      </select>
                    </label>
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Years of experience
                      <Input
                        type="number"
                        min={0}
                        max={60}
                        value={resumePreview.years_experience ?? ""}
                        onChange={(e) =>
                          setResumePreview({
                            ...resumePreview,
                            years_experience: e.target.value === "" ? null : Number(e.target.value),
                          })
                        }
                      />
                    </label>
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Work style
                      <select
                        value={resumePreview.remote_preference ?? ""}
                        onChange={(e) =>
                          setResumePreview({ ...resumePreview, remote_preference: e.target.value || null })
                        }
                        className="w-full rounded-md border border-stone-200 bg-stone-50 px-2 py-1.5 text-xs text-stone-900"
                      >
                        <option value="">Not sure</option>
                        <option value="remote">Remote</option>
                        <option value="hybrid">Hybrid</option>
                        <option value="onsite">On-site</option>
                      </select>
                    </label>
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Location
                      <Input
                        value={resumePreview.location ?? ""}
                        onChange={(e) => setResumePreview({ ...resumePreview, location: e.target.value })}
                        placeholder="e.g. Berlin"
                      />
                    </label>
                    <label className="space-y-1 text-[11px] text-stone-500">
                      Availability
                      <select
                        value={resumePreview.availability ?? ""}
                        onChange={(e) =>
                          setResumePreview({ ...resumePreview, availability: e.target.value || null })
                        }
                        className="w-full rounded-md border border-stone-200 bg-stone-50 px-2 py-1.5 text-xs text-stone-900"
                      >
                        <option value="">Not sure</option>
                        <option value="available_now">Available now</option>
                        <option value="open">Open to opportunities</option>
                      </select>
                    </label>
                  </div>
                  <label className="block space-y-1 text-[11px] text-stone-500">
                    Skills (comma-separated)
                    <Input
                      value={resumeSkillsText}
                      onChange={(e) => setResumeSkillsText(e.target.value)}
                      placeholder="Python, Kubernetes, Terraform"
                    />
                  </label>
                  <div className="flex items-center gap-2">
                    <Button size="sm" disabled={resumeBusy} onClick={() => void confirmResumeImport()}>
                      {resumeBusy ? "Saving…" : "Save resume details"}
                    </Button>
                    <button
                      type="button"
                      className="text-[11px] text-stone-500 underline hover:text-stone-800"
                      onClick={() => {
                        setResumePreview(null);
                        setResumeSkillsText("");
                      }}
                    >
                      Discard
                    </button>
                  </div>
                </div>
              )}
            </div>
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

          <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="flex items-start gap-2">
              <Eye className="mt-0.5 h-3.5 w-3.5 text-stone-500" />
              <div className="text-xs font-medium text-stone-900">
                Who found you
              </div>
            </div>
            {viewers.length === 0 ? (
              <p className="text-[11px] text-stone-500">
                Nobody has been shown your profile in a search yet.
              </p>
            ) : (
              <ul className="space-y-1">
                {viewers.map((v) => (
                  <li key={v.user_id} className="text-[11px] text-stone-600">
                    <span className="font-medium text-stone-900">{v.display_name}</span>
                    {" "}· @{v.agent_handle} · shown {v.times_found}×
                    {v.last_seen_at
                      ? ` · last ${new Date(v.last_seen_at).toLocaleDateString()}`
                      : ""}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="text-xs font-medium text-stone-900">
              What I'm looking for
            </div>
            <p className="text-[11px] text-stone-500">
              Picking Dating also turns on dating introductions above.
            </p>
            <GoalsChecklist
              initialGoals={user.onboarding_goals ?? []}
              submitLabel="Save goals"
              onComplete={() => setNotice("Goals saved.")}
            />
          </div>

          <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="text-xs font-medium text-stone-900">Saved searches</div>
            <p className="text-[11px] text-stone-500">
              Save a search and I&apos;ll check it periodically, emailing you when new matches appear.
            </p>
            <div className="flex items-center gap-2">
              <Input
                value={savedQuery}
                onChange={(e) => setSavedQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void createSavedSearch();
                }}
                placeholder="e.g. product designer in Berlin who works on calm AI interfaces"
                aria-label="Saved search query"
              />
              <Button
                variant="outline"
                size="sm"
                disabled={savedBusy || savedQuery.trim().length < 3}
                onClick={() => void createSavedSearch()}
              >
                Save
              </Button>
            </div>
            {savedSearches.length === 0 ? (
              <p className="text-[11px] text-stone-500">No saved searches yet.</p>
            ) : (
              <ul className="space-y-2">
                {savedSearches.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-start justify-between gap-3 rounded border border-stone-200 px-2.5 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-xs font-medium text-stone-900">
                        {item.name}
                      </div>
                      <div className="truncate text-[11px] text-stone-500">
                        {item.query_text}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <label className="flex items-center gap-1 text-[10px] text-stone-500">
                        <input
                          type="checkbox"
                          checked={item.alerts_enabled}
                          onChange={() => void toggleSavedAlerts(item)}
                          aria-label={`Email alerts for ${item.name}`}
                        />
                        Alerts
                      </label>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={savedBusy}
                        onClick={() => void runSavedSearch(item)}
                      >
                        Run
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => void deleteSavedSearch(item)}
                      >
                        Remove
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="text-xs font-medium text-stone-900">
              Plan — {(user.plan ?? "free").toUpperCase()}
            </div>
            <p className="text-[11px] text-stone-500">
              Paid plans raise your daily search/introduction limits and monthly
              reasoning budget. Candidates always stay free.
            </p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  ["starter", "Starter $6/mo"],
                  ["plus", "Plus $12/mo"],
                  ["premium", "Premium $25/mo"],
                  ["team", "Team $79/seat/mo"],
                ] as const
              ).map(([plan, label]) => (
                <Button
                  key={plan}
                  variant="outline"
                  size="sm"
                  disabled={(user.plan ?? "free") === plan}
                  onClick={() => void openCheckout(plan)}
                >
                  {label}
                </Button>
              ))}
            </div>
            {billingNotice && (
              <p className="text-[11px] text-stone-500">{billingNotice}</p>
            )}
          </div>

                  <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
                    <div className="flex items-start gap-2">
                      <Bell className="mt-0.5 h-3.5 w-3.5 text-stone-500" />
                      <div>
                        <div className="text-xs font-medium text-stone-900">Browser notifications</div>
                        <p className="text-[11px] text-stone-500">
                          Get a notification when someone messages you, even with this tab closed.
                        </p>
                      </div>
                    </div>
                    {pushSupported ? (
                      <button
                        type="button"
                        onClick={() => void togglePush()}
                        disabled={pushBusy}
                        className="rounded-md bg-stone-900 px-3 py-1.5 text-xs font-medium text-stone-50 disabled:opacity-50"
                      >
                        {pushBusy
                          ? "Working…"
                          : pushEnabled
                            ? "Turn off browser notifications"
                            : "Turn on browser notifications"}
                      </button>
                    ) : (
                      <p className="text-[11px] text-stone-500">Not supported in this browser.</p>
                    )}
                  </div>

                  <div className="rounded-md border border-stone-200 p-3.5 space-y-2">
          <div className="flex items-start gap-2">
            <Eye className="mt-0.5 h-3.5 w-3.5 text-stone-500" />
            <div>
              <div className="text-xs font-medium text-stone-900">Who sees what</div>
              <p className="mt-0.5 text-[11px] leading-relaxed text-stone-500">
                Hidden sections stay in your profile for you and your agent, but
                other agents never see them. You can also say "hide my goals" in
                chat.
              </p>
            </div>
          </div>
          {visibilityTitles.length === 0 ? (
            <p className="text-[11px] text-stone-500">No profile sections yet.</p>
          ) : (
            visibilityTitles.map((title) => (
              <div
                key={title}
                className="flex items-center justify-between gap-3"
              >
                <span className="text-xs text-stone-700">{title}</span>
                <Toggle
                  checked={!hiddenSections.includes(title)}
                  label={`Share ${title} with other agents`}
                  disabled={visibilitySaving}
                  onChange={() => void toggleVisibility(title)}
                />
              </div>
            ))
          )}
        </div>

<div className="rounded-md border border-stone-200 p-3.5 space-y-2">
            <div className="flex items-start gap-2">
              <UserX className="mt-0.5 h-3.5 w-3.5 text-stone-500" />
              <div>
                <div className="text-xs font-medium text-stone-900">Delete account</div>
                <p className="text-[11px] text-stone-500">
                  Permanently removes your profile, conversations and requests. This can't be undone.
                </p>
              </div>
            </div>
            {!showDeleteConfirm ? (
              <Button variant="outline" size="sm" onClick={() => setShowDeleteConfirm(true)}>
                Delete account
              </Button>
            ) : (
              <div className="space-y-2">
                <p className="text-[11px] text-stone-500">
                  Type DELETE and enter your password (email sign-in) to confirm.
                </p>
                <Input
                  type="password"
                  aria-label="Password to confirm account deletion"
                  autoComplete="current-password"
                  value={deletePassword}
                  onChange={(e) => setDeletePassword(e.target.value)}
                  placeholder="Password (if you signed up with email)"
                  className="h-9 text-[16px] sm:h-8 sm:text-xs"
                />
                <div className="flex items-center gap-2">
                  <Input
                    aria-label="Type DELETE to confirm account deletion"
                    autoFocus
                    value={confirmText}
                    onChange={(e) => setConfirmText(e.target.value)}
                    placeholder="DELETE"
                    className="h-9 font-mono text-[16px] sm:h-8 sm:text-xs"
                  />
                  <Button
                    variant="default"
                    size="sm"
                    disabled={busy || confirmText !== "DELETE"}
                    onClick={deleteAccount}
                  >
                    Delete
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    onClick={() => {
                      setShowDeleteConfirm(false);
                      setConfirmText("");
                      setDeletePassword("");
                    }}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            )}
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
