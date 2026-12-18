import { useEffect, useState } from "react";
import { api, type Project } from "../api";
import { Card, Pill } from "../components/ui";
import { capLabel } from "../lib/labels";
import { href } from "../lib/route";

// Fictional "source record" texts so every link the agent cites resolves to something.
const RECORD_TEXT: Record<string, (p: Project) => string> = {
  "case-study": (p) => `${p.summary} Delivered ${p.year}. Stack: ${p.stack.join(", ")}.`,
  retro: (p) => `What went well: ${p.highlights[0]?.text ?? ""} What we would do differently: agree acceptance criteria for edge cases before the first sprint.`,
  estimate: (p) => `${p.effort}. Main overrun: payment edge cases discovered in testing.`,
  spec: () => "Integration spec: field mapping, sync schedule, error handling and the contact person on the client side.",
  eval: () => "Evaluation report: 120 questions, expected sources, pass rate per release, list of known failure cases.",
  runbook: () => "Runbook: dry run, reconciliation report, cut-over checklist, rollback plan.",
};

export default function Library({ project, section }: { project?: string; section?: string }) {
  const [projects, setProjects] = useState<Project[]>([]);
  useEffect(() => {
    api.projects().then(setProjects);
  }, []);
  useEffect(() => {
    if (project) document.getElementById(`${project}-${section ?? "top"}`)?.scrollIntoView({ block: "center" });
  }, [project, section, projects.length]);

  return (
    <div className="space-y-4">
      <Card title={`Past-project library (${projects.length} fictional projects)`}>
        <p className="text-sm text-slate-600">
          This is what the agent's two tools read: <code className="text-xs">search_projects(query)</code> ranks projects by capability and wording,
          <code className="text-xs"> get_project(id)</code> returns one full record. Stored in PostgreSQL, seeded from
          <code className="text-xs"> backend/app/data/library.json</code> (see README: "Updating the project library").
        </p>
      </Card>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {projects.map((p) => (
          <section key={p.id} id={`${p.id}-top`} data-testid={`project-${p.id}`}
            className={`bg-white rounded-xl border p-4 ${p.id === project ? "border-indigo-500 ring-2 ring-indigo-200" : "border-slate-200"}`}>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs text-slate-500">{p.id}</span>
              <span className="text-xs text-slate-400">{p.year} · {p.sector}</span>
            </div>
            <h3 className="font-semibold text-slate-900 mt-0.5">
              <a href={href({ page: "library", project: p.id })}>{p.title}</a>
            </h3>
            <p className="text-sm text-slate-600 mt-1">{p.summary}</p>
            <div className="mt-2 flex flex-wrap gap-1">{p.capabilities.map((c) => <Pill key={c} kind="unchanged">{capLabel(c)}</Pill>)}</div>
            <ul className="mt-2 space-y-1 text-xs text-slate-700 list-disc pl-4">
              {p.highlights.map((h, i) => <li key={i}>{h.text}</li>)}
            </ul>
            <div className="mt-3 space-y-1.5">
              {p.records.map((r) => (
                <div key={r.anchor} id={`${p.id}-${r.anchor}`}
                  className={`rounded-md px-2 py-1.5 text-xs ${p.id === project && section === r.anchor ? "bg-indigo-50 border border-indigo-300" : "bg-slate-50"}`}>
                  <b>{r.label}</b> (sample record): {(RECORD_TEXT[r.anchor] ?? (() => ""))(p)}
                </div>
              ))}
            </div>
            <a className="mt-2 inline-block text-xs text-indigo-700 hover:underline" href={`/api/projects/${p.id}`} target="_blank" rel="noreferrer">JSON record ↗</a>
          </section>
        ))}
      </div>
    </div>
  );
}
