import { token } from "../auth/keycloak";

const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8000/api";

async function request<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token() ?? ""}`,
      ...(opts.headers ?? {}),
    },
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? res.statusText);
  return res.json() as Promise<T>;
}

export interface QueryResult {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
}

export interface ChartSpec {
  type: "table" | "line" | "bar" | "pie" | "area" | "counter" | "pivot";
  x?: string;
  series?: string[];
}

export interface ParamDef {
  name: string;
  type: "string" | "number" | "date";
  default?: unknown;
}

export interface DashboardDetail {
  id: string;
  name: string;
  layout: Record<string, unknown>;
  widgets: Array<{ id: string; visualization_id: string; position: Record<string, unknown> }>;
}

export const api = {
  listDataSources: () => request<Array<{ id: string; name: string; type: string }>>("/data-sources"),
  listQueries: () => request<Array<{ id: string; name: string }>>("/queries"),
  runQuery: (
    dataSourceId: string,
    query: string | object,
    opts: { params?: ParamDef[]; paramValues?: Record<string, unknown>; fresh?: boolean } = {},
  ) =>
    request<QueryResult>("/queries/run", {
      method: "POST",
      body: JSON.stringify({
        data_source_id: dataSourceId,
        query,
        params: opts.params ?? [],
        param_values: opts.paramValues ?? {},
        fresh: opts.fresh ?? false,
      }),
    }),
  saveQuery: (name: string, dataSourceId: string, text: string) =>
    request<{ id: string }>("/queries", {
      method: "POST",
      body: JSON.stringify({ name, data_source_id: dataSourceId, text }),
    }),
  createVisualization: (queryId: string, type: ChartSpec["type"], options: Partial<ChartSpec> = {}) =>
    request<{ id: string }>("/visualizations", {
      method: "POST",
      body: JSON.stringify({ query_id: queryId, type, options }),
    }),
  listDashboards: () => request<Array<{ id: string; name: string }>>("/dashboards"),
  getDashboard: (id: string) => request<DashboardDetail>(`/dashboards/${id}`),
  // Runs the visualization's query server-side (tenant-scoped + cached).
  // paramValues carries dashboard-filter / query-param values.
  runWidget: (visualizationId: string, paramValues: Record<string, unknown> = {}) =>
    request<{ spec: ChartSpec; result: QueryResult }>(
      `/visualizations/${visualizationId}/result?param_values=${encodeURIComponent(JSON.stringify(paramValues))}`,
    ),
  exportUrl: (queryId: string, format: "csv" | "json" = "csv", paramValues: Record<string, unknown> = {}) =>
    `${BASE}/queries/${queryId}/export?format=${format}&param_values=${encodeURIComponent(JSON.stringify(paramValues))}`,
};
