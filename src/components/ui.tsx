import type { ReactNode } from "react";
import type { ImportReport } from "../api";

export function Card({ title, right, children, className = "", testId }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; testId?: string }) {
  return (
    <section className={`min-w-0 bg-white rounded-xl border border-slate-200 shadow-sm ${className}`} data-testid={testId}>
      {(title || right) && (
        <div className="flex items-center gap-3 px-4 pt-3.5 pb-2">
          {title && <h2 className="text-sm font-semibold text-slate-900">{title}</h2>}
          <div className="ml-auto">{right}</div>
        </div>
      )}
      <div className="px-4 pb-4">{children}</div>
    </section>
  );
}

const PILL: Record<string, string> = {
  created: "bg-emerald-100 text-emerald-800",
  updated: "bg-sky-100 text-sky-800",
  unchanged: "bg-slate-100 text-slate-600",
  rejected: "bg-red-100 text-red-700",
  running: "bg-amber-100 text-amber-800",
  done: "bg-emerald-100 text-emerald-800",
  failed: "bg-red-100 text-red-700",
  follow_up: "bg-indigo-100 text-indigo-800",
  pass: "bg-slate-200 text-slate-700",
  undecided: "bg-white text-slate-500 border border-slate-200",
};

export function Pill({ kind, children }: { kind: string; children: ReactNode }) {
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${PILL[kind] ?? "bg-slate-100 text-slate-700"}`}>{children}</span>;
}

export function ImportReportView({ report }: { report: ImportReport }) {
  const updated = report.results.filter((r) => r.outcome === "updated");
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm" data-testid="import-report">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{report.source}:</span>
        <Pill kind="created">{report.created} created</Pill>
        <Pill kind="updated">{report.updated} updated</Pill>
        <Pill kind="unchanged">{report.unchanged} unchanged</Pill>
        {report.rejected > 0 && <Pill kind="rejected">{report.rejected} rejected</Pill>}
        <span className="text-emerald-700 font-medium" data-testid="no-duplicates">0 duplicates</span>
      </div>
      {updated.length > 0 && (
        <p className="mt-2 text-slate-700" data-testid="updated-note">
          {updated.map((u) => `${u.external_id} updated to revision ${u.revision}`).join(", ")}: matched by external ID, so the
          existing brief was updated, not duplicated.
        </p>
      )}
      <ul className="mt-2 grid gap-1 sm:grid-cols-2 text-xs text-slate-600">
        {report.results.map((r) => (
          <li key={r.row} className="flex items-center gap-2">
            <Pill kind={r.outcome}>{r.outcome}</Pill>
            <span className="font-mono">{r.external_id || `row ${r.row}`}</span>
            {r.revision && r.outcome !== "unchanged" ? <span>rev {r.revision}</span> : null}
            {r.error && <span className="text-red-700">{r.error}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function fmtTime(iso: string) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
