import { Card } from "../components/ui";

const ROWS: [string, string, string][] = [
  ["Import briefs from CSV and a REST API, match by ID, no duplicates",
    "CSV upload + sample files, POST /api/briefs with curl example; upsert on (sandbox, external_id) with created / updated / unchanged per row and a revision history.",
    "Production: per-integration API tokens, webhook signature check, field mapping for your real CSV export."],
  ["Python backend with FastAPI and PostgreSQL",
    "FastAPI app (backend/app) on PostgreSQL; the same code runs in Docker (docker compose up) and as a Vercel Python function for this demo.",
    "Migrations with Alembic, background worker for runs instead of browser-driven polling."],
  ["AI agent with two tools: search the library, get one engagement",
    "search_projects(query) and get_project(id), shown step by step in the agent trace. With your own OpenAI or Anthropic key the model calls both tools itself (native tool use); the model id is configurable.",
    "Your real library (CRM / wiki / drive export) behind the same two tools; embeddings if keyword search is not enough."],
  ["OpenAI or Anthropic: extract requirements, up to 3 projects, explain with links, say when nothing fits",
    "Claude (shared, no key) or your own OpenAI / Anthropic key extracts requirements and picks at most 3 projects; ids are checked against what the tools returned; each match links to its source records; empty result = 'No relevant past project'.",
    "An evaluation set of your past briefs with the projects a senior reviewer would have picked, re-run on every prompt change."],
  ["React + TypeScript dashboard: compare, edit questions, Follow up / Pass, communication manual",
    "This dashboard: brief next to evidence, editable questions saved to the database, decision buttons, 'copy for my email' instead of sending.",
    "Reviewer accounts and roles; audit log of decisions."],
  ["First milestone: same brief twice, no match, AI timeout + retry without losing edits",
    "The four walkthrough cards on the dashboard; each is covered by an automated end-to-end test.",
    "-"],
  ["Handover: source, tests, Docker, guide to updating the library",
    "Public repo with pytest + Vitest + Playwright suites, Dockerfile + docker-compose.yml, README section 'Updating the project library'.",
    "-"],
];

export default function ScopeMap() {
  return (
    <Card title="How this demo maps to your scope">
      <div className="overflow-x-auto">
        <table className="w-full text-sm min-w-[720px]">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="py-2 pr-3 w-[28%]">Your requirement</th>
              <th className="py-2 pr-3">In this demo</th>
              <th className="py-2 w-[28%]">Next step in the real build</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map(([a, b, c]) => (
              <tr key={a} className="border-t border-slate-100 align-top">
                <td className="py-2.5 pr-3 font-medium text-slate-900">{a}</td>
                <td className="py-2.5 pr-3 text-slate-700">{b}</td>
                <td className="py-2.5 text-slate-500">{c}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3 className="mt-5 text-sm font-semibold text-slate-900">What is simulated or simplified here</h3>
      <ul className="mt-1.5 text-sm text-slate-600 list-disc pl-5 space-y-1">
        <li>All briefs, clients and past projects are fictional sample data.</li>
        <li>The "AI times out" case is triggered by a switch; real timeouts (no answer within 100 s) take the same path.</li>
        <li>Without your own key the model runs through a shared, rate-limited gateway. When it is busy, the run falls back to a deterministic rules engine and says so on the result.</li>
        <li>Nothing is ever sent to a client. Questions are copied by the reviewer into their own email.</li>
      </ul>
    </Card>
  );
}
