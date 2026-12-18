import { describe, expect, it } from "vitest";
import { href, parseRoute } from "./route";
import { addQuestion, editQuestion, mergeServerQuestions, noMatchDetail, questionsAsText, removeQuestion } from "./questions";
import type { Question } from "../api";

describe("route", () => {
  it("parses dashboard with a selected brief", () => {
    expect(parseRoute("#/?brief=BR-1001")).toEqual({ page: "dashboard", brief: "BR-1001" });
  });
  it("parses library source-record links produced by the backend", () => {
    expect(parseRoute("#/library/P-001?section=retro")).toEqual({ page: "library", project: "P-001", section: "retro" });
  });
  it("round-trips hrefs", () => {
    for (const r of [{ page: "import" }, { page: "library", project: "P-004" }, { page: "dashboard", brief: "BR-1003" }] as const) {
      expect(parseRoute(href(r))).toMatchObject(r);
    }
  });
});

describe("questions", () => {
  const base: Question[] = [{ id: "a", text: "Which provider?", origin: "agent", edited: false }];
  it("marks an edited agent question so a re-run never overwrites it", () => {
    expect(editQuestion(base, "a", "Stripe or Mollie?")[0]).toMatchObject({ text: "Stripe or Mollie?", edited: true });
  });
  it("adds reviewer questions and removes by id", () => {
    const list = addQuestion(base, "Mine", "m");
    expect(list[1]).toMatchObject({ origin: "reviewer", text: "Mine" });
    expect(removeQuestion(list, "a").map((q) => q.id)).toEqual(["m"]);
  });
  it("formats questions for manual copy", () => {
    expect(questionsAsText("Portal", base)).toBe('Questions before we quote "Portal":\n1. Which provider?');
  });
});

describe("mergeServerQuestions: a refresh never overwrites reviewer edits", () => {
  const q = (id: string, text: string, origin: Question["origin"] = "agent", edited = false): Question => ({ id, text, origin, edited });
  const server = [q("a", "Which provider?"), q("b", "VAT?"), q("c", "Budget?")];

  it("keeps the text of a question that is being edited (not saved yet)", () => {
    const local = [q("a", "Which provider?"), q("b", "VAT?"), q("c", "Budget range for phase 1 and", "agent", true)];
    const out = mergeServerQuestions(local, server, new Set(["c"]));
    expect(out.map((x) => x.text)).toEqual(["Which provider?", "VAT?", "Budget range for phase 1 and"]);
  });
  it("takes server versions of untouched questions and appends new agent suggestions", () => {
    const local = [q("a", "old"), q("b", "VAT?")];
    const out = mergeServerQuestions(local, [...server, q("d", "New suggestion")], new Set());
    expect(out.map((x) => x.id)).toEqual(["a", "b", "c", "d"]);
    expect(out[0].text).toBe("Which provider?");
  });
  it("keeps an edited question in place even if the server replaced it (re-run before the save landed)", () => {
    const local = [q("a", "Stripe or Mollie?", "agent", true), q("b", "VAT?")];
    const out = mergeServerQuestions(local, [q("b", "VAT?"), q("x", "Fresh agent question")], new Set(["a"]));
    expect(out.map((x) => x.id)).toEqual(["a", "b", "x"]);
  });
  it("keeps unsaved new questions and honours local removals", () => {
    const local = [q("a", "Which provider?"), q("n", "", "reviewer")];
    const out = mergeServerQuestions(local, server, new Set(["n"]), new Set(["b"]));
    expect(out.map((x) => x.id)).toEqual(["a", "n", "c"]);
  });
});

describe("noMatchDetail", () => {
  it("drops the repeated heading", () => {
    expect(noMatchDetail("No relevant past project. The closest hit only overlaps on generic words.")).toBe("The closest hit only overlaps on generic words.");
    expect(noMatchDetail("No relevant past project: none of the searches returned a project")).toBe("none of the searches returned a project");
    expect(noMatchDetail("No relevant past project.")).toBe("");
    expect(noMatchDetail("Nothing in the library covers firmware.")).toBe("Nothing in the library covers firmware.");
  });
});
