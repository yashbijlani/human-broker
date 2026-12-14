import React from "react";

/** Last-resort boundary: a render crash shows a retry instead of a blank page. */
export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error("render_failed", error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="min-h-screen flex flex-col items-center justify-center gap-3 bg-stone-50 px-4 text-center">
        <p className="text-sm text-stone-700">
          Something went wrong showing this page.
        </p>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="rounded-md bg-stone-900 px-4 py-2 text-sm text-stone-50 hover:bg-stone-700"
        >
          Reload
        </button>
      </div>
    );
  }
}
