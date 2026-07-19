import ReactECharts from "echarts-for-react";
import { QueryResult } from "../api/client";

export type ChartType = "table" | "line" | "bar" | "pie" | "area" | "counter" | "pivot";

export interface ChartSpec {
  type: ChartType;
  x?: string;       // column for the category axis / labels
  series?: string[]; // value columns
}

function col(result: QueryResult, name?: string): number {
  return name ? result.columns.indexOf(name) : -1;
}

/** Renders a query result as a chart or table. Pure presentation — the result
 *  is already tenant-scoped by the backend before it ever reaches here. */
export function Visualization({ result, spec }: { result: QueryResult; spec: ChartSpec }) {
  if (spec.type === "table") return <ResultTable result={result} />;

  if (spec.type === "counter") {
    const v = result.rows[0]?.[0];
    return <div style={{ fontSize: 48, fontWeight: 700 }}>{String(v ?? "—")}</div>;
  }

  const xi = col(result, spec.x);
  const labels = xi >= 0 ? result.rows.map((r) => String(r[xi])) : result.rows.map((_, i) => String(i));
  const seriesCols = spec.series?.length ? spec.series : result.columns.slice(xi >= 0 ? 1 : 0);

  const series = seriesCols.map((name) => {
    const ci = col(result, name);
    const data = result.rows.map((r) => Number(r[ci]));
    if (spec.type === "pie") {
      return { type: "pie", name, data: labels.map((l, i) => ({ name: l, value: data[i] })) };
    }
    return {
      type: spec.type === "area" ? "line" : spec.type,
      name,
      areaStyle: spec.type === "area" ? {} : undefined,
      data,
    };
  });

  const option =
    spec.type === "pie"
      ? { tooltip: {}, legend: {}, series }
      : { tooltip: {}, legend: {}, xAxis: { type: "category", data: labels }, yAxis: { type: "value" }, series };

  return <ReactECharts option={option} style={{ height: 320 }} />;
}

export function ResultTable({ result }: { result: QueryResult }) {
  return (
    <table border={1} cellPadding={4} style={{ borderCollapse: "collapse" }}>
      <thead><tr>{result.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
      <tbody>
        {result.rows.map((row, i) => (
          <tr key={i}>{row.map((v, j) => <td key={j}>{String(v)}</td>)}</tr>
        ))}
      </tbody>
    </table>
  );
}
