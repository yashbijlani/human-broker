import React from "react";
import { cn } from "@/lib/utils";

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

function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|_[^_]+_|\[[^\]]+\]\([^)\s]+\)|https?:\/\/[^\s<]+|www\.[^\s<]+)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-stone-900">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[12px] text-stone-800 border border-stone-200/70"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    const mdLink = part.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
    if (mdLink) {
      const [, label, hrefRaw] = mdLink;
      const href = hrefRaw.trim();
      if (/^(https?:|mailto:)/i.test(href)) {
        return (
          <a key={idx} href={href} target="_blank" rel="noopener noreferrer" className="underline decoration-current/40 underline-offset-2 break-words hover:decoration-current">
            {label}
          </a>
        );
      }
      return <React.Fragment key={idx}>{label}</React.Fragment>;
    }
    if (
      part.startsWith("http://") ||
      part.startsWith("https://") ||
      part.startsWith("www.")
    ) {
      return <React.Fragment key={idx}>{linkifyText(part)}</React.Fragment>;
    }
    if (part.startsWith("_") && part.endsWith("_") && part.length > 2) {
      return (
        <em key={idx} className="italic text-stone-600">
          {part.slice(1, -1)}
        </em>
      );
    }
    return <React.Fragment key={idx}>{linkifyText(part)}</React.Fragment>;
  });
}

export function MarkdownView({
  content,
  className,
}: {
  content: string;
  className?: string;
}) {
  const lines = content.split("\n");
  const elements: React.ReactNode[] = [];
  let listItems: string[] = [];

  const flushList = (keyPrefix: string) => {
    if (listItems.length > 0) {
      elements.push(
        <ul key={`${keyPrefix}-ul`} className="my-1.5 space-y-1 pl-4 list-disc text-stone-700">
          {listItems.map((item, i) => (
            <li key={i} className="text-[13.5px] leading-relaxed">
              {renderInline(item)}
            </li>
          ))}
        </ul>
      );
      listItems = [];
    }
  };

  lines.forEach((rawLine, index) => {
    const line = rawLine.trim();
    if (!line) {
      flushList(`line-${index}`);
      return;
    }
    if (line.startsWith("# ")) {
      flushList(`line-${index}`);
      elements.push(
        <h1
          key={index}
          className="mt-2 mb-1 text-base font-semibold tracking-tight text-stone-900"
        >
          {renderInline(line.slice(2))}
        </h1>
      );
    } else if (line.startsWith("## ")) {
      flushList(`line-${index}`);
      elements.push(
        <h2
          key={index}
          className="mt-3.5 mb-1 text-xs font-semibold uppercase tracking-wider text-stone-500"
        >
          {renderInline(line.slice(3))}
        </h2>
      );
    } else if (line.startsWith("> ")) {
      flushList(`line-${index}`);
      elements.push(
        <blockquote
          key={index}
          className="my-1.5 border-l-2 border-stone-300 pl-3 text-[13px] italic text-stone-600"
        >
          {renderInline(line.slice(2))}
        </blockquote>
      );
    } else if (line.startsWith("- ") || line.startsWith("* ")) {
      listItems.push(line.slice(2));
    } else {
      flushList(`line-${index}`);
      elements.push(
        <p key={index} className="my-1.5 text-[13.5px] leading-relaxed text-stone-800">
          {renderInline(line)}
        </p>
      );
    }
  });

  flushList("final");

  return <div className={cn("space-y-1", className)}>{elements}</div>;
}
