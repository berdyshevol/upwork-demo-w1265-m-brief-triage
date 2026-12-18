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
