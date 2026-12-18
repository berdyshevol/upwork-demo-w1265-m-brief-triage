import { describe, expect, it } from "vitest";
import { href, parseRoute } from "./route";
import { addQuestion, editQuestion, questionsAsText, removeQuestion } from "./questions";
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
