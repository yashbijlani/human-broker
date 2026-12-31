import React, { useEffect, useState } from "react";

/** Sidebar geometry + persisted light/dark preference for the app shell. */
export function useAppChrome() {
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem("hb-sidebar-width"));
      return saved >= 56 && saved <= 384 ? saved : 256;
    } catch {
      return 256;
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem("hb-sidebar-width", String(sidebarWidth));
    } catch {
      /* private mode */
    }
  }, [sidebarWidth]);

  const sidebarCollapsed = sidebarWidth < 96;
  const startSidebarDrag = (e: React.PointerEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarWidth;
    const move = (ev: PointerEvent) => {
      setSidebarWidth(Math.min(384, Math.max(56, startW + ev.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      document.body.style.cursor = "";
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    document.body.style.cursor = "col-resize";
  };

  const [theme, setTheme] = useState<"light" | "dark">(() =>
    typeof document !== "undefined" &&
    document.documentElement.classList.contains("dark")
      ? "dark"
      : "light",
  );

  // The inline script in index.html already applied the stored choice; this keeps React in
  // sync when the toggle changes it and remembers the choice for the next visit.
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem("hb-theme", theme);
    } catch {
      /* private mode: the class still applies for this page */
    }
  }, [theme]);

  return { sidebarWidth, sidebarCollapsed, startSidebarDrag, theme, setTheme };
}
