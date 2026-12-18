import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type BriefDetail, type BriefRow, type Decision, type ImportReport, type Question, type Run, type Session, type TraceStep } from "../api";
import { Card, ImportReportView, Pill, fmtTime } from "../components/ui";
import { addQuestion, editQuestion, mergeServerQuestions, noMatchDetail, questionsAsText, removeQuestion } from "../lib/questions";
import { capLabel, ENGINE_LABELS } from "../lib/labels";
import { href } from "../lib/route";

const DECISION_LABEL: Record<Decision, string> = { undecided: "Undecided", follow_up: "Follow up", pass: "Pass" };

type ReviewState = { questions: Question[]; decision: Decision; note: string };
type Dirty = { q: Set<string>; removed: Set<string>; decision: boolean; note: boolean };
const SAVE_DEBOUNCE_MS = 600;
const cleanDirty = (): Dirty => ({ q: new Set(), removed: new Set(), decision: false, note: false });

export default function Dashboard({ selected, session }: { selected?: string; session: Session; onChanged?: () => void }) {
  const [rows, setRows] = useState<BriefRow[]>([]);
  const [detail, setDetail] = useState<BriefDetail | null>(null);
  const [questions, setQuestions] = useState<Question[]>([]);
  const [decision, setDecision] = useState<Decision>("undecided");
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState<string>("");
  const [report, setReport] = useState<ImportReport | null>(null);
  const [engine, setEngine] = useState<"auto" | "rules">("auto");
  const [simulateTimeout, setSimulateTimeout] = useState(false);
  const [byokKey, setByokKey] = useState(() => sessionStorage.getItem("bt_byok") ?? "");
  const [byokModel, setByokModel] = useState(() => sessionStorage.getItem("bt_byok_model") ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [autoRun, setAutoRun] = useState<string | null>(null);

  const current = selected ?? rows[0]?.external_id;

  // The reviewer's working copy. Server refreshes (run finished, retry, import) are merged into it and never
  // overwrite a question, decision or note that has unsaved local changes; edits are saved while typing (debounced).
  const review = useRef<ReviewState>({ questions: [], decision: "undecided", note: "" });
  const dirty = useRef<Dirty>(cleanDirty());
  const reviewOf = useRef<string | undefined>(undefined); // brief the working copy belongs to
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const saveChain = useRef<Promise<void>>(Promise.resolve());

  const apply = useCallback((patch: Partial<ReviewState>) => {
    review.current = { ...review.current, ...patch };
    if (patch.questions) setQuestions(patch.questions);
    if (patch.decision !== undefined) setDecision(patch.decision);
    if (patch.note !== undefined) setNote(patch.note);
  }, []);

  const loadRows = useCallback(() => api.briefs().then(setRows), []);

  /** Saves the working copy now. Snapshot is taken synchronously, requests run one after another. */
  const flush = useCallback((): Promise<void> => {
    clearTimeout(saveTimer.current);
    saveTimer.current = undefined;
    const id = reviewOf.current;
    const d = dirty.current;
    if (!id || (!d.q.size && !d.removed.size && !d.decision && !d.note)) return saveChain.current;
    const snap = review.current;
    const removedSnap = [...d.removed];
    const decisionChanged = d.decision;
    saveChain.current = saveChain.current.then(async () => {
      try {
        await api.saveReview(id, { questions: snap.questions.filter((q) => q.text.trim()), decision: snap.decision, note: snap.note });
        if (reviewOf.current !== id || dirty.current !== d) return; // switched brief meanwhile
        const now = review.current;
        for (const qid of [...d.q]) {
          const sent = snap.questions.find((q) => q.id === qid);
          const cur = now.questions.find((q) => q.id === qid);
          if (!cur || (sent && sent.text === cur.text && cur.text.trim())) d.q.delete(qid);
        }
        removedSnap.forEach((r) => d.removed.delete(r));
        if (now.note === snap.note) d.note = false;
        if (now.decision === snap.decision) d.decision = false;
        setSaved(`Saved ${new Date().toLocaleTimeString()}`);
        if (decisionChanged) loadRows().catch(() => undefined);
      } catch (e) {
        setErr((e as Error).message);
      }
    });
    return saveChain.current;
  }, [loadRows]);

  const scheduleSave = useCallback(() => {
    clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => void flush(), SAVE_DEBOUNCE_MS);
  }, [flush]);

  const loadDetail = useCallback(async (id: string) => {
    const d = await api.brief(id);
    if (reviewOf.current !== id) {
      reviewOf.current = id;
      dirty.current = cleanDirty();
      apply({ questions: d.review.questions, decision: d.review.decision, note: d.review.note });
    } else {
      const dd = dirty.current;
      apply({
        questions: mergeServerQuestions(review.current.questions, d.review.questions, dd.q, dd.removed),
        decision: dd.decision ? review.current.decision : d.review.decision,
        note: dd.note ? review.current.note : d.review.note,
      });
      if (dd.q.size || dd.removed.size || dd.decision || dd.note) scheduleSave();
    }
    setDetail(d);
  }, [apply, scheduleSave]);

  useEffect(() => {
    loadRows().catch((e) => setErr(e.message));
  }, [loadRows]);
  useEffect(() => {
    if (!current) return;
    void flush(); // pending edits belong to the previously open brief
    loadDetail(current).catch((e) => setErr(e.message));
  }, [current, loadDetail, flush]);
  useEffect(() => {
    const onHide = () => void flush();
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener("pagehide", onHide);
      void flush();
    };
  }, [flush]);

  const latest: Run | undefined = detail?.runs[0];

  // Advance a running run step by step (state lives in Postgres, so any instance can serve the next step).
  const polling = useRef(false);
  useEffect(() => {
    if (!latest || latest.status !== "running" || !current) return;
    const t = setInterval(async () => {
      if (polling.current) return;
      polling.current = true;
      try {
        const r = await api.advance(latest.id);
        if (r.status !== "running") {
          await loadDetail(current);
          await loadRows();
        } else {
          setDetail((d) => (d ? { ...d, runs: [r, ...d.runs.slice(1)] } : d));
        }
      } catch (e) {
        setErr((e as Error).message);
      } finally {
        polling.current = false;
      }
    }, 1200);
    return () => clearInterval(t);
  }, [latest?.id, latest?.status, current, loadDetail, loadRows]);

  const editQ = (id: string, text: string) => {
    dirty.current.q.add(id);
    apply({ questions: editQuestion(review.current.questions, id, text) });
    scheduleSave();
  };
  const removeQ = (id: string) => {
    dirty.current.q.delete(id);
    dirty.current.removed.add(id);
    apply({ questions: removeQuestion(review.current.questions, id) });
    void flush();
  };
  const addQ = () => {
    const next = addQuestion(review.current.questions);
    dirty.current.q.add(next[next.length - 1].id);
    apply({ questions: next });
  };
  const decide = (v: Decision) => {
    dirty.current.decision = true;
    apply({ decision: v });
    void flush();
  };
  const editNote = (v: string) => {
    dirty.current.note = true;
    apply({ note: v });
    scheduleSave();
  };

  const run = useCallback(async (retryOf?: number) => {
    if (!current) return;
    setBusy(true);
    setErr(null);
    try {
      await flush();
      await api.startRun(current, { engine, simulate_timeout: retryOf ? false : simulateTimeout, retry_of: retryOf ?? null },
        byokKey ? { key: byokKey, model: byokModel } : undefined);
      if (simulateTimeout && !retryOf) setSimulateTimeout(false);
      await loadDetail(current);
      await loadRows();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [current, engine, simulateTimeout, byokKey, byokModel, flush, loadDetail, loadRows]);

  // Walkthrough card 1: open a brief and start the agent in one click.
  useEffect(() => {
    if (!autoRun || busy || !detail || detail.brief.external_id !== autoRun || reviewOf.current !== autoRun) return;
    setAutoRun(null);
    if (detail.runs[0]?.status !== "running") void run();
    if (window.innerWidth < 1024) document.querySelector("[data-testid=evidence]")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [autoRun, busy, detail, run]);

  const importSample = async (variant: "v1" | "v2") => {
    const r = await api.importSample(variant);
    setReport(r);
    await loadRows();
    if (current) await loadDetail(current);
  };

  const go = (id: string, opts: { timeout?: boolean; run?: boolean } = {}) => {
    if (opts.timeout) setSimulateTimeout(true);
    if (opts.run) {
      setEngine("auto");
      setAutoRun(id);
    }
    window.location.hash = href({ page: "dashboard", brief: id });
  };

  return (
    <div className="space-y-4">
      <Walkthrough onImport={importSample} go={go} />
      {report && <ImportReportView report={report} />}
      {err && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{err}</div>}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[230px_minmax(0,1fr)_minmax(0,1.15fr)] items-start">
        {/* Inbox */}
        <Card title={`Inbox (${rows.length})`} testId="inbox">
          <ul className="flex lg:flex-col gap-2 overflow-x-auto lg:overflow-visible -mx-1 px-1 pb-1">
            {rows.map((b) => (
              <li key={b.external_id} className="min-w-[200px] lg:min-w-0">
                <a href={href({ page: "dashboard", brief: b.external_id })} data-testid={`brief-${b.external_id}`}
                  className={`block rounded-lg border px-3 py-2 text-sm ${b.external_id === current ? "border-indigo-500 bg-indigo-50" : "border-slate-200 hover:bg-slate-50"}`}>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-slate-500 whitespace-nowrap shrink-0">{b.external_id}</span>
                    {b.revision > 1 && <Pill kind="updated">rev {b.revision}</Pill>}
                    <span className="ml-auto"><Pill kind={b.decision}>{DECISION_LABEL[b.decision]}</Pill></span>
                  </div>
                  <div className="font-medium text-slate-900 leading-snug mt-0.5">{b.title}</div>
                  <div className="text-[11px] text-slate-500 mt-0.5 flex gap-2">
                    {b.run_status === null && <span>not analysed</span>}
                    {b.run_status === "running" && <span className="text-amber-700">agent running</span>}
                    {b.run_status === "failed" && <span className="text-red-700">last run failed</span>}
                    {b.run_status === "done" && <span>{b.match_count ? `${b.match_count} match${b.match_count > 1 ? "es" : ""}` : "no match"}</span>}
                    {b.run_status && b.run_revision !== null && b.run_revision < b.revision && <span className="text-sky-700">brief changed since run</span>}
                  </div>
                </a>
              </li>
            ))}
          </ul>
        </Card>

        {/* Brief + reviewer workspace */}
        <div className="space-y-4 min-w-0">
          {detail && (
            <Card testId="brief-panel"
              title={<span className="flex items-center gap-2"><span className="font-mono text-xs text-slate-500 whitespace-nowrap shrink-0">{detail.brief.external_id}</span>{detail.brief.title}</span>}
              right={<Pill kind={detail.brief.revision > 1 ? "updated" : "unchanged"}>revision {detail.brief.revision}</Pill>}>
              <div className="text-xs text-slate-500">{detail.brief.client_label}</div>
              <dl className="mt-3 grid grid-cols-3 gap-2 text-xs">
                <Meta k="Received" v={detail.brief.received_at} />
                <Meta k="Budget" v={detail.brief.budget} />
                <Meta k="Deadline" v={detail.brief.deadline} />
              </dl>
              <p className="mt-3 text-sm leading-relaxed text-slate-700 whitespace-pre-line" data-testid="brief-description">{detail.brief.description}</p>
              <details className="mt-3 text-xs text-slate-500">
                <summary className="cursor-pointer select-none">Import history ({detail.imports.length}), matched by external ID</summary>
                <ul className="mt-1.5 space-y-1" data-testid="import-history">
                  {detail.imports.map((i, n) => (
                    <li key={n} className="flex gap-2 items-center"><Pill kind={i.outcome}>{i.outcome}</Pill> rev {i.revision} · {i.source} · {fmtTime(i.at)}</li>
                  ))}
                </ul>
              </details>
              <div className="mt-3 border-t border-slate-100 pt-3">
                <div className="text-xs font-medium text-slate-700 mb-2">Reviewer decision</div>
                <div className="flex flex-wrap gap-2" role="group" aria-label="Decision">
                  {(["follow_up", "pass"] as const).map((d) => (
                    <button key={d} data-testid={`decide-${d}`} aria-pressed={decision === d}
                      onClick={() => decide(decision === d ? "undecided" : d)}
                      className={`rounded-md px-3 py-1.5 text-sm font-medium border ${decision === d
                        ? d === "follow_up" ? "bg-indigo-600 border-indigo-600 text-white" : "bg-slate-700 border-slate-700 text-white"
                        : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}>
                      {DECISION_LABEL[d]}
                    </button>
                  ))}
                </div>
                <textarea value={note} onChange={(e) => editNote(e.target.value)} onBlur={() => void flush()} rows={1}
                  placeholder="Internal note (optional)" aria-label="Internal note"
                  className="mt-2 w-full rounded-md border border-slate-200 px-2 py-1.5 text-sm" />
                <p className="mt-1 text-[11px] text-slate-500">All client communication stays manual: this app never emails or messages the client.</p>
              </div>
            </Card>
          )}

          {detail && (
            <Card title="Questions to ask before quoting" testId="questions"
              right={<span className="text-[11px] text-slate-400" data-testid="saved">{saved}</span>}>
              <p className="text-xs text-slate-500 mb-2">Suggested by the agent, edited by you. Saved to the database as you type; a re-run or retry never overwrites them.</p>
              <ol className="space-y-2">
                {questions.map((q, i) => (
                  <li key={q.id} className="flex gap-2 items-start">
                    <span className="text-xs text-slate-400 mt-2 w-4">{i + 1}.</span>
                    <textarea value={q.text} rows={2} style={{ fieldSizing: "content" } as React.CSSProperties} aria-label={`Question ${i + 1}`} data-testid="question-input"
                      onChange={(e) => editQ(q.id, e.target.value)}
                      onBlur={() => void flush()}
                      className="flex-1 resize-y rounded-md border border-slate-200 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-300" />
                    <div className="flex flex-col items-end gap-1">
                      <span className="text-[10px] text-slate-400">{q.origin === "reviewer" ? "yours" : q.edited ? "edited" : "agent"}</span>
                      <button aria-label="Remove question" className="text-slate-400 hover:text-red-600 text-xs"
                        onClick={() => removeQ(q.id)}>remove</button>
                    </div>
                  </li>
                ))}
                {questions.length === 0 && <li className="text-sm text-slate-400">No questions yet. Run the agent or add your own.</li>}
              </ol>
              <div className="mt-2 flex flex-wrap gap-2">
                <button className="rounded-md border border-slate-300 px-2.5 py-1 text-xs hover:bg-slate-50" data-testid="add-question"
                  onClick={addQ}>+ Add question</button>
                <button className="rounded-md border border-slate-300 px-2.5 py-1 text-xs hover:bg-slate-50"
                  onClick={() => navigator.clipboard?.writeText(questionsAsText(detail.brief.title, questions)).then(() => setSaved("Copied: paste it into your own email"))}>
                  Copy for my email
                </button>
              </div>

            </Card>
          )}
        </div>

        {/* Evidence */}
        <div className="min-w-0">
          {detail && (
            <Evidence detail={detail} latest={latest} busy={busy} run={run} engine={engine} setEngine={setEngine}
              simulateTimeout={simulateTimeout} setSimulateTimeout={setSimulateTimeout}
              byokKey={byokKey} setByokKey={(k) => { setByokKey(k); sessionStorage.setItem("bt_byok", k); }}
              byokModel={byokModel} setByokModel={(m) => { setByokModel(m); sessionStorage.setItem("bt_byok_model", m); }}
              sharedModel={session.shared_model} />
          )}
        </div>
      </div>
    </div>
  );
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-md bg-slate-50 px-2 py-1.5">
      <dt className="text-[10px] uppercase tracking-wide text-slate-400">{k}</dt>
      <dd className={v ? "text-slate-800" : "text-amber-700 italic"}>{v || "not stated"}</dd>
    </div>
  );
}

function Walkthrough({ onImport, go }: { onImport: (v: "v1" | "v2") => void; go: (id: string, opts?: { timeout?: boolean; run?: boolean }) => void }) {
  const step = "rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs flex flex-col gap-1.5";
  const btn = "self-start rounded-md bg-slate-900 text-white px-2.5 py-1 text-xs hover:bg-slate-700";
  return (
    <section aria-label="First milestone walkthrough" className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4" data-testid="walkthrough">
      <div className={`${step} border-indigo-300 ring-1 ring-indigo-200`}>
        <b className="text-slate-900">1 · Watch the agent work</b>
        <span className="text-slate-600">One click: opens the billing brief and runs the AI agent. Tool calls appear live, then up to 3 past projects with links and the questions to ask.</span>
        <button className="self-start rounded-md bg-indigo-600 text-white px-2.5 py-1 text-xs font-medium hover:bg-indigo-500"
          onClick={() => go("BR-1001", { run: true })} data-testid="go-run">Run the agent on BR-1001</button>
      </div>
      <div className={step}>
        <b className="text-slate-900">2 · Nothing fits</b>
        <span className="text-slate-600">A firmware brief: the agent says "No relevant past project" instead of forcing one.</span>
        <button className={btn} onClick={() => go("BR-1003")}>Open BR-1003</button>
      </div>
      <div className={step}>
        <b className="text-slate-900">3 · Same brief arrives twice</b>
        <span className="text-slate-600">Re-send the CSV with BR-1001 edited and BR-1007 new. Matched by external ID.</span>
        <div className="flex flex-wrap gap-2">
          <button className={btn} onClick={() => onImport("v2")} data-testid="import-v2">Re-import updated CSV</button>
          <button className="self-start rounded-md border border-slate-300 px-2.5 py-1 hover:bg-slate-50" onClick={() => onImport("v1")} data-testid="import-v1">Same CSV again</button>
        </div>
      </div>
      <div className={step}>
        <b className="text-slate-900">4 · AI service times out</b>
        <span className="text-slate-600">Run with the timeout switch on and keep typing in a question: nothing you write is lost, then Retry.</span>
        <button className={btn} onClick={() => go("BR-1001", { timeout: true })} data-testid="go-timeout">Set up timeout on BR-1001</button>
      </div>
    </section>
  );
}

function Evidence(props: {
  detail: BriefDetail; latest?: Run; busy: boolean; run: (retryOf?: number) => void;
  engine: "auto" | "rules"; setEngine: (e: "auto" | "rules") => void;
  simulateTimeout: boolean; setSimulateTimeout: (v: boolean) => void;
  byokKey: string; setByokKey: (k: string) => void; byokModel: string; setByokModel: (m: string) => void; sharedModel: boolean;
}) {
  const { detail, latest, busy, run } = props;
  const lastDone = detail.runs.find((r) => r.status === "done");
  const shown = latest?.status === "done" ? latest : lastDone;
  const running = latest?.status === "running";
  const provider = keyProvider(props.byokKey);
  return (
    <Card title="Evidence from past projects" testId="evidence"
      right={latest && <span className="text-[11px] text-slate-500">run #{latest.attempt}</span>}>
      {/* controls */}
      <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 flex flex-wrap items-center gap-3 text-xs">
        <button onClick={() => run()} disabled={busy || running} data-testid="run-agent"
          className="rounded-md bg-indigo-600 text-white px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50">
          {running ? "Agent running..." : detail.runs.length ? "Re-run agent" : "Run agent"}
        </button>
        <label className="flex items-center gap-1.5">
          Engine
          <select value={props.engine} onChange={(e) => props.setEngine(e.target.value as "auto" | "rules")} data-testid="engine"
            className="rounded border border-slate-300 bg-white px-1.5 py-1">
            <option value="auto">{props.sharedModel ? "Claude (shared, no key) → rules if busy" : "Auto (rules: no model configured)"}</option>
            <option value="rules">Rules engine only (instant)</option>
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-red-800">
          <input type="checkbox" checked={props.simulateTimeout} onChange={(e) => props.setSimulateTimeout(e.target.checked)} data-testid="simulate-timeout" />
          Simulate AI timeout on next run
        </label>
        <details className="w-full" data-testid="byok">
          <summary className="cursor-pointer text-slate-500 select-none">Optional: use your own OpenAI or Anthropic key (native tool-use loop)</summary>
          <div className="mt-1.5 grid gap-1.5 sm:grid-cols-[minmax(0,1fr)_170px]">
            <input type="password" value={props.byokKey} onChange={(e) => props.setByokKey(e.target.value.trim())} placeholder="sk-... (OpenAI) or sk-ant-... (Anthropic)"
              className="w-full rounded border border-slate-300 px-2 py-1 font-mono" aria-label="Your OpenAI or Anthropic API key" />
            <input value={props.byokModel} onChange={(e) => props.setByokModel(e.target.value.trim())}
              placeholder={provider === "openai" ? "model: gpt-5" : provider === "anthropic" ? "model: claude-opus-5-5" : "model id (optional)"}
              className="w-full rounded border border-slate-300 px-2 py-1 font-mono" aria-label="Model id (optional)" />
          </div>
          <p className="mt-1 text-slate-500" data-testid="byok-provider">
            {provider ? `Detected: ${provider === "openai" ? "OpenAI" : "Anthropic"} key. ` : props.byokKey ? "Not an OpenAI (sk-...) or Anthropic (sk-ant-...) key. " : ""}
            Sent with the run request only, used for that call, never stored or logged. Kept in this tab's sessionStorage.
          </p>
        </details>
      </div>

      {/* status */}
      {running && (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 flex items-center gap-2" data-testid="run-running">
          <span className="h-2 w-2 shrink-0 rounded-full bg-amber-500 animate-pulse" />
          <span>Agent running · {(latest!.engine_note || ENGINE_LABELS[latest!.engine]).replace(/\.\s*$/, "")}</span>
        </div>
      )}
      {latest?.status === "failed" && (
        <div className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-900" data-testid="run-failed">
          <div className="font-medium">Run #{latest.attempt} failed</div>
          <div className="mt-0.5">{latest.error}</div>
          <button onClick={() => run(latest.id)} disabled={busy} data-testid="retry"
            className="mt-2 rounded-md bg-red-700 text-white px-3 py-1 text-sm hover:bg-red-600 disabled:opacity-50">Retry run</button>
          {shown && <div className="mt-1.5 text-xs text-red-800">Below: the last successful run (#{shown.attempt}), kept for reference.</div>}
        </div>
      )}
      {latest?.status === "done" && latest.retry_of && (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-900" data-testid="retry-ok">
          Retry succeeded (run #{latest.attempt}). Your edited questions and decision were kept.
        </div>
      )}
      {running && latest!.trace.length > 0 && (
        <ol className="mt-2 space-y-1 font-mono text-[11px]" data-testid="live-trace" aria-live="polite">
          {latest!.trace.map((t, i) => <TraceItem key={i} t={t} />)}
        </ol>
      )}
      {!latest && <p className="mt-4 text-sm text-slate-500">Not analysed yet. Run the agent to extract requirements and search the project library.</p>}

      {shown?.result && (
        <div className="mt-3 space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Pill kind={shown.engine === "rules" ? "unchanged" : "follow_up"}>{ENGINE_LABELS[shown.engine]}</Pill>
            {shown.engine_note && <span className="text-slate-500" data-testid="engine-note">{shown.engine_note}</span>}
            {shown.brief_revision < detail.brief.revision && <Pill kind="updated">brief changed since this run: re-run</Pill>}
          </div>

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Extracted requirements</h3>
            <ul className="mt-1.5 flex flex-wrap gap-1.5" data-testid="requirements">
              {shown.result.requirements.map((r, i) => (
                <li key={i} className="rounded-md border border-slate-200 px-2 py-1 text-xs" title={r.text}>
                  <span className="font-medium">{capLabel(r.capability)}</span>
                  <span className="text-slate-500"> · {r.text.slice(0, 110)}</span>
                </li>
              ))}
              {shown.result.requirements.length === 0 && <li className="text-xs text-slate-500">None recognised in our capability taxonomy.</li>}
            </ul>
          </div>

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Relevant past projects (max 3)</h3>
            {shown.result.matches.length === 0 ? (
              <div className="mt-1.5 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-sm" data-testid="no-match">
                <div className="font-semibold text-slate-900">No relevant past project</div>
                {noMatchDetail(shown.result.no_match_reason) && <div className="text-slate-600 mt-0.5">{noMatchDetail(shown.result.no_match_reason)}</div>}
              </div>
            ) : (
              <ol className="mt-1.5 space-y-2" data-testid="matches">
                {shown.result.matches.map((m, i) => (
                  <li key={m.project_id} className="rounded-lg border border-slate-200 p-3" data-testid="match">
                    <div className="flex items-start gap-2">
                      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white text-[11px]">{i + 1}</span>
                      <div className="min-w-0">
                        <a href={href({ page: "library", project: m.project_id })} className="font-medium text-slate-900 hover:text-indigo-700">
                          <span className="font-mono text-xs text-slate-500 mr-1">{m.project_id}</span>{m.title}
                        </a>
                        <div className="mt-1 flex flex-wrap gap-1">{m.covered.map((c) => <Pill key={c} kind="created">{capLabel(c)}</Pill>)}</div>
                        <p className="mt-1.5 text-sm text-slate-700">{m.explanation}</p>
                        <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                          {m.records.map((r) => (
                            <a key={r.url} href={r.url} target={r.url.startsWith("/api/") ? "_blank" : undefined} rel="noreferrer"
                              className="text-indigo-700 hover:underline" data-testid="source-link">{r.label} ↗</a>
                          ))}
                        </div>
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>

          <details className="group" open data-testid="trace">
            <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-500 select-none">
              Agent trace: tools search_projects + get_project ({shown.trace.filter((t) => t.kind === "tool").length} calls)
            </summary>
            <ol className="mt-1.5 space-y-1 font-mono text-[11px]">
              {shown.trace.map((t, i) => <TraceItem key={i} t={t} />)}
            </ol>
          </details>
        </div>
      )}

      {detail.runs.length > 0 && (
        <details className="mt-4 text-xs text-slate-500">
          <summary className="cursor-pointer select-none">Run history ({detail.runs.length})</summary>
          <ul className="mt-1.5 space-y-1" data-testid="run-history">
            {detail.runs.map((r) => (
              <li key={r.id} className="flex flex-wrap gap-2 items-center">
                <Pill kind={r.status}>{r.status}</Pill> #{r.attempt} · {ENGINE_LABELS[r.engine]} · {fmtTime(r.started_at)}
                {r.retry_of && <span>· retry</span>}{r.simulate_timeout && <span>· timeout simulated</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

function TraceItem({ t }: { t: TraceStep }) {
  return (
    <li className={`rounded px-2 py-1 break-words ${t.kind === "tool" ? "bg-slate-900 text-slate-100" : t.kind === "error" ? "bg-red-50 text-red-800" : "bg-slate-100 text-slate-700"}`}>
      <span className={t.kind === "tool" ? "text-emerald-300" : ""}>{t.name}</span>({Object.entries(t.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")})
      <span className="opacity-60"> · {t.by}</span>
      <div className="opacity-80">→ {Array.isArray(t.result) ? t.result.join(", ") : t.result}</div>
    </li>
  );
}

function keyProvider(key: string): "openai" | "anthropic" | null {
  if (key.startsWith("sk-ant-")) return "anthropic";
  if (key.startsWith("sk-")) return "openai";
  return null;
}
