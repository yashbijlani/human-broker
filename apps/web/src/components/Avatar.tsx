import { useState } from "react";

import { avatarUrl } from "@/lib/api";

/** Initials disc that becomes the uploaded picture once one exists. */
export function Avatar({
  name,
  userId,
  version = 0,
  className = "",
}: {
  name: string;
  userId?: string;
  version?: number;
  className?: string;
}) {
  const [failedVersion, setFailedVersion] = useState<number | null>(null);
  const initials = name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
  const showImage = Boolean(userId) && version > 0 && failedVersion !== version;

  return (
    <div
      className={`flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-stone-200 font-medium text-stone-600 dark:bg-stone-300/30 dark:text-stone-300 ${className}`}
    >
      {showImage ? (
        <img
          src={avatarUrl(userId as string, version)}
          alt=""
          className="h-full w-full object-cover"
          onError={() => setFailedVersion(version)}
        />
      ) : (
        <span>{initials || "?"}</span>
      )}
    </div>
  );
}
