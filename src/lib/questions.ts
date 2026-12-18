import type { Question } from "../api";

export function editQuestion(list: Question[], id: string, text: string): Question[] {
  return list.map((q) => (q.id === id ? { ...q, text, edited: q.origin === "agent" ? true : q.edited } : q));
}

export function addQuestion(list: Question[], text = "", id = Math.random().toString(16).slice(2, 10)): Question[] {
  return [...list, { id, text, origin: "reviewer", edited: false }];
}

export function removeQuestion(list: Question[], id: string): Question[] {
  return list.filter((q) => q.id !== id);
}

/** Plain text the reviewer copies into their own email; the app never sends anything. */
export function questionsAsText(title: string, list: Question[]): string {
  const items = list.map((q) => q.text.trim()).filter(Boolean);
  return [`Questions before we quote "${title}":`, ...items.map((t, i) => `${i + 1}. ${t}`)].join("\n");
}

/**
 * Applies a review fetched from the server (after a run, retry, import or refresh) to the reviewer's local list
 * without losing anything the reviewer is still editing:
 * - a question with unsaved local changes (`dirty`) keeps its local text and its position,
 * - a question added locally and not saved yet stays,
 * - a question removed locally stays removed even if the server still has it,
 * - questions only the server has (new agent suggestions) are appended.
 */
export function mergeServerQuestions(
  local: Question[],
  server: Question[],
  dirty: ReadonlySet<string>,
  removed: ReadonlySet<string> = new Set(),
): Question[] {
  const serverById = new Map(server.map((q) => [q.id, q]));
  const localIds = new Set(local.map((q) => q.id));
  const out: Question[] = [];
  for (const q of local) {
    if (dirty.has(q.id)) out.push(q);
    else if (serverById.has(q.id)) out.push(serverById.get(q.id)!);
  }
  for (const q of server) if (!localIds.has(q.id) && !removed.has(q.id)) out.push(q);
  return out;
}

/** Removes a leading "No relevant past project" from a reason shown under that same heading. */
export function noMatchDetail(reason: string | null | undefined): string {
  return (reason ?? "").replace(/^\s*no relevant past project\s*[.:\-–]?\s*/i, "").trim();
}
