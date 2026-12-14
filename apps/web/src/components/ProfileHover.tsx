import React, { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Avatar } from "@/components/Avatar";
import { DemoProfileChip, TagPill } from "@/components/PersonProfileModal";
import { type SharedProfileSummary } from "@/lib/api";

interface ProfileHoverProps {
  name: string;
  userId?: string;
  avatarVersion?: number;
  summary?: SharedProfileSummary | null;
  reason?: string;
  isSynthetic?: boolean;
  children: React.ReactNode;
}

const CARD_W = 300;

/**
 * X-style hover card over a person's avatar/name. Desktop pointers only;
 * click still opens the full profile modal (touch path unchanged).
 */
export function ProfileHover({
  name,
  userId,
  avatarVersion = 0,
  summary,
  reason,
  isSynthetic,
  children,
}: ProfileHoverProps) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number }>({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLSpanElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const showTimer = useRef<number | null>(null);
  const hideTimer = useRef<number | null>(null);
  const tooltipId = useId();

  const description = summary?.summary || reason || "";

  const clearTimers = () => {
    if (showTimer.current) window.clearTimeout(showTimer.current);
    if (hideTimer.current) window.clearTimeout(hideTimer.current);
    showTimer.current = hideTimer.current = null;
  };

  const place = () => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const cardH = cardRef.current?.offsetHeight ?? 200;
    const left = Math.max(
      8,
      Math.min(rect.left, window.innerWidth - CARD_W - 8),
    );
    const below = rect.bottom + 10 + cardH < window.innerHeight - 8;
    setPos({ top: below ? rect.bottom + 10 : Math.max(8, rect.top - cardH - 10), left });
  };

  const scheduleShow = () => {
    if (!summary && !reason) return;
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    clearTimers();
    showTimer.current = window.setTimeout(() => {
      setOpen(true);
      requestAnimationFrame(place);
    }, 350);
  };

  const scheduleHide = () => {
    clearTimers();
    hideTimer.current = window.setTimeout(() => setOpen(false), 180);
  };

  // Re-place once measured; close on scroll/resize/Escape so it never detaches.
  useEffect(() => {
    if (!open) return;
    place();
    const close = () => setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      window.removeEventListener("keydown", onKey);
    };
    // place is stable enough for this lifecycle
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => clearTimers, []);

  return (
    <span
      ref={triggerRef}
      className="inline-block"
      onMouseEnter={scheduleShow}
      onMouseLeave={scheduleHide}
      onFocus={scheduleShow}
      onBlur={scheduleHide}
    >
      {children}
      {open &&
        createPortal(
          <div
            ref={cardRef}
            id={tooltipId}
            role="tooltip"
            style={{ top: pos.top, left: pos.left, width: CARD_W }}
            className="pointer-events-none fixed z-50 rounded-xl border border-stone-200 bg-white p-4 shadow-xl dark:border-stone-700 dark:bg-stone-800"
          >
            <div className="flex items-start gap-3">
              <Avatar
                name={name}
                userId={userId}
                version={avatarVersion}
                className="h-10 w-10 shrink-0 text-[13px]"
              />
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-x-1.5 text-[14px] font-semibold text-stone-900 dark:text-stone-100">
                  <span className="truncate">{name}</span>
                  {isSynthetic && <DemoProfileChip />}
                </p>
                <p className="truncate text-[12px] text-stone-500 dark:text-stone-400">
                  {name.split(" ")[0]}&apos;s agent
                </p>
                {(summary?.gender || summary?.location) && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {summary.gender && (
                      <TagPill
                        label={
                          summary.gender.charAt(0).toUpperCase() +
                          summary.gender.slice(1)
                        }
                      />
                    )}
                    {summary.location && <TagPill label={summary.location} />}
                  </div>
                )}
              </div>
            </div>
            {summary?.headline && (
              <p className="mt-2.5 text-[12.5px] italic text-stone-500 dark:text-stone-400">
                {summary.headline}
              </p>
            )}
            <p
              className={`text-[12.5px] leading-relaxed ${
                summary?.headline ? "mt-1.5" : "mt-2.5"
              } ${description ? "text-stone-700 dark:text-stone-200" : "text-stone-500 dark:text-stone-400"}`}
            >
              {description || `${name} hasn't shared a description yet.`}
            </p>
          </div>,
          document.body,
        )}
    </span>
  );
}
