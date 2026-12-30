import React from "react";

const URL_RE = /((?:https?:\/\/|www\.)[^\s<]+)/g;
const TRAILING_PUNCT = /[.,;:!?\]}'"]+$/;

/** Turns bare URLs in plain text into safe new-tab links. */
export function linkifyText(text: string): React.ReactNode {
  const parts = text.split(URL_RE);
  return parts.map((part, idx) => {
    if (!part) return null;
    const isUrl = part.startsWith("http://") || part.startsWith("https://") || part.startsWith("www.");
    if (!isUrl) return <React.Fragment key={idx}>{part}</React.Fragment>;
    const trailing = part.match(TRAILING_PUNCT)?.[0] ?? "";
    const url = trailing ? part.slice(0, -trailing.length) : part;
    const href = url.startsWith("www.") ? `https://${url}` : url;
    return (
      <React.Fragment key={idx}>
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="underline decoration-current/40 underline-offset-2 break-words hover:decoration-current"
        >
          {url}
        </a>
        {trailing}
      </React.Fragment>
    );
  });
}
