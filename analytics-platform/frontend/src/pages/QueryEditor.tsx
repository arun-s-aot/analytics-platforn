import { useEffect, useMemo, useState } from "react";
import { api, ParamDef, QueryResult } from "../api/client";

const PLACEHOLDER_RE = /\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}/g;

function extractParams(text: string): string[] {
  const names = new Set<string>();
  for (const m of text.matchAll(PLACEHOLDER_RE)) names.add(m[1]);
  return [...names];
}

export function QueryEditor() {
  const [sources, setSources] = useState<Array<{ id: string; name: string; type: string }>>([]);
  const [sourceId, setSourceId] = useState("");
  const [sql, setSql] = useState("SELECT status, count(*) FROM submissions WHERE status = {{status}} GROUP BY status");
  const [values, setValues] = useState<Record<string, string>>({ status: "open" });
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const paramNames = useMemo(() => extractParams(sql), [sql]);

  useEffect(() => {
    api.listDataSources().then((s) => {
      setSources(s);
      if (s[0]) setSourceId(s[0].id);
    });
  }, []);

  async function run() {
    setError(null);
    // All detected placeholders are declared as string params here; the backend
    // binds them as data (never interpolated), so values can't inject SQL.
    const params: ParamDef[] = paramNames.map((name) => ({ name, type: "string" }));
    try {
      setResult(await api.runQuery(sourceId, sql, { params, paramValues: values }));
    } catch (e) {
      setError((e as Error).message);
      setResult(null);
    }
  }

  return (
    <div>
      <h2>Query editor</h2>
      <select value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
        {sources.map((s) => (
          <option key={s.id} value={s.id}>{s.name} ({s.type})</option>
        ))}
      </select>
      <textarea value={sql} onChange={(e) => setSql(e.target.value)}
                rows={6} style={{ width: "100%", fontFamily: "monospace", marginTop: 8 }} />
      {paramNames.length > 0 && (
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "8px 0" }}>
          {paramNames.map((name) => (
            <label key={name} style={{ fontSize: 13 }}>
              {name}:{" "}
              <input value={values[name] ?? ""}
                     onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))} />
            </label>
          ))}
        </div>
      )}
      <button onClick={run}>Run</button>
      {error && <p style={{ color: "crimson" }}>Rejected: {error}</p>}
      {result && (
        <table border={1} cellPadding={4} style={{ marginTop: 12, borderCollapse: "collapse" }}>
          <thead><tr>{result.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {result.rows.map((row, i) => (
              <tr key={i}>{row.map((v, j) => <td key={j}>{String(v)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
