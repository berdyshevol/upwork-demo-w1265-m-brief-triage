import { useState } from "react";
import { api, type ImportReport, type Session } from "../api";
import { Card, ImportReportView } from "../components/ui";

const SAMPLE = {
  external_id: "BR-1003",
  title: "Beehive scale firmware",
  client_label: "Client C (sample) - agri-tech startup",
  received_at: "2026-12-03",
  budget: "EUR 14,000",
  deadline: "April",
  description:
    "Embedded firmware for a LoRaWAN beehive scale: weight and temperature sampling every 15 minutes, two years of battery life and over-the-air firmware updates. Budget raised after the first call.",
};

export default function ApiDocs({ session }: { session: Session }) {
  const [body, setBody] = useState(JSON.stringify(SAMPLE, null, 2));
  const [report, setReport] = useState<ImportReport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const origin = window.location.origin;
  const curl = `curl -X POST ${origin}/api/briefs \\
  -H "Content-Type: application/json" \\
  -H "X-Import-Key: ${session.import_key}" \\
  -d '${JSON.stringify(SAMPLE)}'`;

  const send = async () => {
    try {
      setReport(await api.importRest(JSON.parse(body), session.import_key));
      setErr(null);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] items-start">
      <Card title="POST /api/briefs: upsert by external_id" testId="api-docs">
        <div className="text-sm text-slate-700 space-y-2">
          <p>Send one brief as a JSON object, or up to 50 as <code className="text-xs">{`{"briefs": [...]}`}</code>.</p>
          <table className="w-full text-xs border border-slate-200 rounded">
            <tbody>
              {[
                ["external_id", "required", "Your ID (letters, digits, . _ -). The match key: same ID = same brief."],
                ["title", "required", "max 140 chars"],
                ["description", "required", "max 2,000 chars"],
                ["client_label, received_at, budget, deadline", "optional", "short text"],
              ].map(([f, r, d]) => (
                <tr key={f} className="border-t border-slate-100"><td className="p-1.5 font-mono">{f}</td><td className="p-1.5 text-slate-500">{r}</td><td className="p-1.5">{d}</td></tr>
              ))}
            </tbody>
          </table>
          <p>Response: counts of <b>created / updated / unchanged / rejected</b> and one result per brief with its new revision.
            Header <code className="text-xs">X-Import-Key</code> selects your demo sandbox (in production this would be a real API token per integration).</p>
        </div>
        <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Try it from a terminal</h3>
        <pre className="mt-1.5 overflow-x-auto rounded-lg bg-slate-900 text-slate-100 p-3 text-[11px] leading-relaxed" data-testid="curl">{curl}</pre>
        <p className="mt-1.5 text-xs text-slate-500">Run it twice: the first call updates BR-1003 to a new revision, the second reports it unchanged. Then open BR-1003 on the dashboard.</p>
        <p className="mt-1 text-xs text-slate-500">OpenAPI schema: <a className="text-indigo-700 hover:underline" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a></p>
      </Card>
      <Card title="Or send it from here">
        <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={12} aria-label="JSON body" data-testid="api-body"
          className="w-full rounded-md border border-slate-300 p-2 font-mono text-[11px]" />
        <button onClick={send} className="mt-2 rounded-md bg-slate-900 text-white px-3 py-1.5 text-sm" data-testid="api-send">POST /api/briefs</button>
        {err && <div className="mt-3 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800">{err}</div>}
        {report && <div className="mt-3"><ImportReportView report={report} /></div>}
      </Card>
    </div>
  );
}
