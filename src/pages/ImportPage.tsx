import { useState } from "react";
import { api, type ImportReport } from "../api";
import { Card, ImportReportView } from "../components/ui";

export default function ImportPage({ onChanged }: { onChanged: () => void }) {
  const [report, setReport] = useState<ImportReport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);

  const done = (r: ImportReport) => {
    setReport(r);
    setErr(null);
    onChanged();
  };
  const fail = (e: unknown) => setErr((e as Error).message);

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 items-start">
      <Card title="Import from CSV" testId="csv-import">
        <p className="text-sm text-slate-600">
          Columns: <code className="text-xs">external_id, title, client_label, received_at, budget, deadline, description</code>.
          Rows are matched by <b>external_id</b>: a known ID updates the existing brief (revision +1), an identical row is
          reported as unchanged, a new ID creates a brief. Never a duplicate.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="rounded-md bg-slate-900 text-white px-3 py-1.5 text-sm" data-testid="load-sample-v1"
            onClick={() => api.importSample("v1").then(done, fail)}>Load sample CSV (6 briefs)</button>
          <button className="rounded-md bg-slate-900 text-white px-3 py-1.5 text-sm" data-testid="load-sample-v2"
            onClick={() => api.importSample("v2").then(done, fail)}>Load updated sample CSV</button>
        </div>
        <div className="mt-2 text-xs text-slate-500 flex gap-3">
          <a className="text-indigo-700 hover:underline" href="/api/sample.csv?variant=v1">Download sample v1</a>
          <a className="text-indigo-700 hover:underline" href="/api/sample.csv?variant=v2">Download sample v2 (BR-1001 edited, BR-1007 new)</a>
        </div>
        <div className="mt-4 border-t border-slate-100 pt-3">
          <label className="text-sm font-medium text-slate-700">Or upload your own CSV (max 50 rows, 64 KB)</label>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <input type="file" accept=".csv,text/csv" data-testid="csv-file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
            <button disabled={!file} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-40" data-testid="upload-csv"
              onClick={() => file && api.importCsv(file).then(done, fail)}>Upload</button>
          </div>
        </div>
        {err && <div className="mt-3 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800">{err}</div>}
        {report && <div className="mt-3"><ImportReportView report={report} /></div>}
        {report && <a href="#/" className="mt-3 inline-block text-sm text-indigo-700 hover:underline">Open the review dashboard →</a>}
      </Card>
      <Card title="Import from a REST API">
        <p className="text-sm text-slate-600">
          The same upsert runs behind <code className="text-xs">POST /api/briefs</code>. Your form tool, CRM or mailbox parser can push
          briefs as they arrive. The REST API tab has a ready-to-run curl command with this sandbox's import key.
        </p>
        <a href="#/api" className="mt-3 inline-block rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">Open REST API docs</a>
      </Card>
    </div>
  );
}
