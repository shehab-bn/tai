"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import Providers from "@/components/Providers";
import ModelRoutes from "@/components/ModelRoutes";

import Plans from "../../components/Plans";
import Usage from "../../components/Usage";
import PluginAdmin from "../../components/PluginAdmin";
import SafetyControls from "../../components/SafetyControls";
import SystemHealth from "../../components/SystemHealth";
import DisplayModels from "../../components/DisplayModels";
import SpendControls from "../../components/SpendControls";
import Connectors from "../../components/Connectors";
import WebSearch from "../../components/WebSearch";

const tabs = { providers: "Providers", routes: "Model routes", display: "Model catalog", plans: "Plans", usage: "Usage", spend: "Spending", health: "System health", safety: "Content safety", plugins: "Plugins", webSearch: "Web search", connectors: "Connectors" };
const panels = { providers: Providers, routes: ModelRoutes, display: DisplayModels, plans: Plans, usage: Usage, spend: SpendControls, health: SystemHealth, safety: SafetyControls, plugins: PluginAdmin, webSearch: WebSearch, connectors: Connectors };

export default function Admin() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [view, setView] = useState<keyof typeof tabs>("providers");

  useEffect(() => {
    api.me().then((me) => setAllowed(me.platform_admin)).catch(() => setAllowed(false));
  }, []);

  const Panel = panels[view];
  return (
    <main className="page">
      <div className="page-inner">
        <a className="link" href="/">Back to TosAI</a>
        <h1>Platform admin</h1>
        {allowed === null && <p role="status">Checking platform access…</p>}
        {allowed === false && <p>Sign in as a platform admin to open platform settings.</p>}
        {allowed && <>
          <nav className="row" aria-label="Platform settings">
            {(Object.keys(tabs) as (keyof typeof tabs)[]).map((tab) =>
              <button key={tab} className="btn" type="button" aria-pressed={view === tab}
                onClick={() => setView(tab)}>{tabs[tab]}</button>)}
          </nav>
          <Panel />
        </>}
      </div>
    </main>
  );
}
