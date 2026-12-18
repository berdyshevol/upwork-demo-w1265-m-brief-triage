// Tiny hash router: #/, #/import, #/api, #/library, #/library/P-001?section=retro, #/scope; ?brief=BR-1001 on the dashboard.

export type Route =
  | { page: "dashboard"; brief?: string }
  | { page: "import" }
  | { page: "api" }
  | { page: "library"; project?: string; section?: string }
  | { page: "scope" };

export function parseRoute(hash: string): Route {
  const h = hash.replace(/^#/, "") || "/";
  const [path, query = ""] = h.split("?");
  const params = new URLSearchParams(query);
  const parts = path.split("/").filter(Boolean);
  switch (parts[0]) {
    case undefined:
      return { page: "dashboard", brief: params.get("brief") ?? undefined };
    case "import":
      return { page: "import" };
    case "api":
      return { page: "api" };
    case "scope":
      return { page: "scope" };
    case "library":
      return { page: "library", project: parts[1], section: params.get("section") ?? undefined };
    default:
      return { page: "dashboard" };
  }
}

export function href(route: Route): string {
  switch (route.page) {
    case "dashboard":
      return route.brief ? `#/?brief=${encodeURIComponent(route.brief)}` : "#/";
    case "library":
      return route.project ? `#/library/${route.project}${route.section ? `?section=${route.section}` : ""}` : "#/library";
    default:
      return `#/${route.page}`;
  }
}
