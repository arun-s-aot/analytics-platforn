import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { api, DashboardDetail, ParamDef } from "../api/client";
import { Visualization } from "./Visualization";

type WidgetResult = Awaited<ReturnType<typeof api.runWidget>>;

/** Renders a dashboard as a grid of widgets. A dashboard-level filter bar
 *  (declared in dashboard.layout.filters) feeds param values into EVERY widget
 *  query; widgets that don't reference a filter simply ignore the extra value.
 *  All data is scoped to the caller's tenant by the backend. */
export function Dashboard() {
  const { id } = useParams();
  const [dash, setDash] = useState<DashboardDetail | null>(null);
  const [widgetData, setWidgetData] = useState<Record<string, WidgetResult>>({});
  const [filterValues, setFilterValues] = useState<Record<string, string>>({});

  const filters: ParamDef[] = useMemo(
    () => (dash?.layout?.filters as ParamDef[] | undefined) ?? [],
    [dash],
  );

  const loadWidgets = useCallback(
    async (d: DashboardDetail, values: Record<string, string>) => {
      const entries = await Promise.all(
        d.widgets.map(async (w) => [w.id, await api.runWidget(w.visualization_id, values)] as const),
      );
      setWidgetData(Object.fromEntries(entries));
    },
    [],
  );

  useEffect(() => {
    if (!id) return;
    api.getDashboard(id).then((d) => {
      setDash(d);
      const initial: Record<string, string> = {};
      for (const f of (d.layout?.filters as ParamDef[] | undefined) ?? []) {
        initial[f.name] = String(f.default ?? "");
      }
      setFilterValues(initial);
      loadWidgets(d, initial);
    });
  }, [id, loadWidgets]);

  if (!dash) return <p style={{ padding: 24 }}>Loading…</p>;

  return (
    <div style={{ padding: 24 }}>
      <h2>{dash.name}</h2>
      {filters.length > 0 && (
        <div style={{ display: "flex", gap: 12, alignItems: "end", marginBottom: 16 }}>
          {filters.map((f) => (
            <label key={f.name} style={{ fontSize: 13 }}>
              {f.name}:{" "}
              <input
                type={f.type === "date" ? "date" : f.type === "number" ? "number" : "text"}
                value={filterValues[f.name] ?? ""}
                onChange={(e) => setFilterValues((v) => ({ ...v, [f.name]: e.target.value }))}
              />
            </label>
          ))}
          <button onClick={() => loadWidgets(dash, filterValues)}>Apply</button>
        </div>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: 16 }}>
        {dash.widgets.map((w) => {
          const wd = widgetData[w.id];
          return (
            <div key={w.id} style={{ border: "1px solid #ddd", borderRadius: 8, padding: 12 }}>
              {wd ? <Visualization result={wd.result} spec={wd.spec} /> : <span>Loading widget…</span>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
