export function redactMarkdown(markdown: string, hiddenSections: string[]): string {
  if (!hiddenSections.length) return markdown;
  const hidden = new Set(hiddenSections.map((s) => s.trim().toLowerCase()));
  const kept: string[] = [];
  let skipping = false;
  for (const line of markdown.split("\n")) {
    if (line.startsWith("## ")) {
      skipping = hidden.has(line.slice(3).trim().toLowerCase());
      if (skipping) continue;
    } else if (line.startsWith("# ")) {
      skipping = false;
    }
    if (!skipping) kept.push(line);
  }
  return kept.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
