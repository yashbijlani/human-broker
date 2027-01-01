import { X } from "lucide-react";

export function IncomingMessageToast({
  title,
  body,
  onView,
  onDismiss,
}: {
  title: string;
  body: string;
  onView: () => void;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      className="fixed right-4 bottom-20 z-50 w-[calc(100vw-2rem)] max-w-sm rounded-md border border-stone-300 bg-white p-3 shadow-lg sm:bottom-6"
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-medium text-stone-900">{title}</div>
          <p className="mt-0.5 line-clamp-2 text-xs text-stone-500">{body}</p>
        </div>
        <button
          type="button"
          aria-label="Dismiss notification"
          onClick={onDismiss}
          className="rounded p-0.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <button
        type="button"
        onClick={onView}
        className="mt-2 rounded-md bg-stone-900 px-3 py-1.5 text-xs font-medium text-stone-50 hover:bg-stone-800"
      >
        View message
      </button>
    </div>
  );
}
