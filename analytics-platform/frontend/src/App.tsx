import { useEffect, useState } from "react";
import { Link, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { Dashboard } from "./pages/Dashboard";
import { QueryEditor } from "./pages/QueryEditor";

function Home() {
  const [dashboards, setDashboards] = useState<Array<{ id: string; name: string }>>([]);
  useEffect(() => {
    api.listDashboards().then(setDashboards).catch(() => setDashboards([]));
  }, []);
  return (
    <div style={{ padding: 24 }}>
      <QueryEditor />
      <h3>Dashboards</h3>
      <ul>
        {dashboards.map((d) => (
          <li key={d.id}><Link to={`/dashboards/${d.id}`}>{d.name}</Link></li>
        ))}
      </ul>
    </div>
  );
}

export function App() {
  return (
    <div>
      <header style={{ padding: "12px 24px", borderBottom: "1px solid #ddd" }}>
        <Link to="/" style={{ textDecoration: "none", color: "inherit" }}>
          <strong>Analytics Platform</strong>
        </Link>{" "}
        — multitenant, tenant-key guarded
      </header>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/dashboards/:id" element={<Dashboard />} />
      </Routes>
    </div>
  );
}
