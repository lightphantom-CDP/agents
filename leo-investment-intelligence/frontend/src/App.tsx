import { useState } from "react";
import { PERSONAS, Persona } from "./api";
import { AnalystWorkspace } from "./pages/AnalystWorkspace";
import { SecurityOps } from "./pages/SecurityOps";
import { SellerPortal } from "./pages/SellerPortal";
import { Audit } from "./pages/Audit";

type Tab = "analyst" | "seller" | "security" | "audit";

const TABS: { id: Tab; label: string }[] = [
  { id: "analyst", label: "Analyst workspace" },
  { id: "seller", label: "Seller portal" },
  { id: "security", label: "Security operations" },
  { id: "audit", label: "Audit and NIST" },
];

export function App() {
  const [tab, setTab] = useState<Tab>("analyst");
  const [persona, setPersona] = useState<Persona>(PERSONAS[0]);

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <strong>Leo Investment Intelligence</strong>
          <span>AI due diligence with continuous security monitoring</span>
        </div>
        <label className="persona">
          Signed in as
          <select
            value={persona.id}
            onChange={(e) => setPersona(PERSONAS.find((p) => p.id === e.target.value) ?? PERSONAS[0])}
          >
            {PERSONAS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label} ({p.role})
              </option>
            ))}
          </select>
        </label>
      </header>

      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "tab active" : "tab"} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>

      <main>
        {tab === "analyst" && <AnalystWorkspace persona={persona} />}
        {tab === "seller" && <SellerPortal persona={persona} />}
        {tab === "security" && <SecurityOps persona={persona} />}
        {tab === "audit" && <Audit persona={persona} />}
      </main>
    </div>
  );
}
