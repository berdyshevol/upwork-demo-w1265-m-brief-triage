import { useCallback, useEffect, useState } from "react";
import { api, type Session } from "./api";
import { href, parseRoute, type Route } from "./lib/route";
import Dashboard from "./pages/Dashboard";
import ImportPage from "./pages/ImportPage";
import ApiDocs from "./pages/ApiDocs";
import Library from "./pages/Library";
import ScopeMap from "./pages/ScopeMap";

const NAV: { label: string; route: Route }[] = [
  { label: "Review dashboard", route: { page: "dashboard" } },
  { label: "Import briefs", route: { page: "import" } },
  { label: "REST API", route: { page: "api" } },
  { label: "Project library", route: { page: "library" } },
  { label: "Scope map", route: { page: "scope" } },
];

export default function App() {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash));
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0); // bump to make pages reload their data

  useEffect(() => {
    const on = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  useEffect(() => {
    api.session().then(setSession).catch((e) => setError(String(e.message ?? e)));
  }, []);

  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  const reset = async () => {
    if (!confirm("Reset this demo session to the original six sample briefs?")) return;
    await api.reset();
    window.location.hash = "#/";
    refresh();
  };

  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-white border-b border-slate-200 md:sticky top-0 z-20" data-testid="site-header">
        <div className="max-w-[1480px] mx-auto px-3 md:px-4 lg:px-6 flex flex-wrap items-center gap-x-4 md:gap-x-6 gap-y-1.5 py-2 md:py-3">
          <a href="#/" className="flex items-center gap-2 font-semibold text-slate-900 shrink-0">
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-indigo-600 text-white text-sm">BT</span>
            Brief Triage
          </a>
          <span className="rounded-full bg-amber-100 text-amber-800 text-xs font-medium px-2.5 py-0.5 whitespace-nowrap" data-testid="sample-badge">
            Sample data<span className="hidden sm:inline">: fictional briefs and projects</span>
          </span>
          <nav className="flex gap-1 text-sm order-last w-full overflow-x-auto whitespace-nowrap -mx-1 px-1 md:order-none md:w-auto md:overflow-visible md:flex-wrap md:mx-0 md:px-0"
            aria-label="Main">
            {NAV.map((n) => {
              const active = n.route.page === route.page;
              return (
                <a key={n.label} href={href(n.route)}
                  className={`shrink-0 px-2.5 md:px-3 py-1 md:py-1.5 rounded-md ${active ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                  {n.label}
                </a>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-xs text-slate-500">
            {session && <span className="hidden lg:inline">Your sandbox: {session.workspace}</span>}
            <button onClick={reset} className="rounded-md border border-slate-300 px-2.5 py-1 hover:bg-slate-50 whitespace-nowrap">Reset demo</button>
          </div>
        </div>
      </header>

      <main className="flex-1 w-full max-w-[1480px] mx-auto px-4 lg:px-6 py-5">
        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">Could not start the demo session: {error}</div>
        )}
        {session && route.page === "dashboard" && <Dashboard key={version} selected={route.brief} session={session} onChanged={refresh} />}
        {session && route.page === "import" && <ImportPage onChanged={refresh} />}
        {session && route.page === "api" && <ApiDocs session={session} />}
        {route.page === "library" && <Library project={route.project} section={route.section} />}
        {route.page === "scope" && <ScopeMap />}
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-[1480px] mx-auto px-4 lg:px-6 py-4 text-xs text-slate-500 flex flex-wrap gap-x-6 gap-y-1">
          <span>Demo prototype. All briefs, clients and past projects are fictional sample data. Nothing is ever sent to a client from this app.</span>
          <span>Each browser gets its own sandbox in PostgreSQL; it is deleted after 7 days.</span>
          <a className="text-indigo-700 hover:underline ml-auto" href="https://oleg-berdyshev.vercel.app" target="_blank" rel="noreferrer">
            Built by Oleg Berdyshev
          </a>
        </div>
      </footer>
    </div>
  );
}
