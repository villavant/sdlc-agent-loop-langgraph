import { useEffect, useState } from "react";

// Si existe frontend/public/cix-logo.png (el logo oficial), se usa; si no, un
// distintivo con el degradado de marca del CIX.
function CixMark() {
  const [official, setOfficial] = useState(true);
  if (official) {
    return (
      <img
        src="cix-logo.png"
        alt="CIX BCP"
        className="size-9 shrink-0 rounded-full object-cover"
        onError={() => setOfficial(false)}
      />
    );
  }
  return (
    <div
      className="cix-mark flex size-9 shrink-0 items-center justify-center rounded-full text-[13px] font-black lowercase tracking-tight text-white"
      aria-label="CIX BCP"
    >
      cix
    </div>
  );
}
import { Settings } from "lucide-react";
import { getConfig, getIntegrations } from "../api";
import { Badge } from "./ui/badge";
import SettingsModal from "./SettingsModal";

export default function Header() {
  const [cfg, setCfg] = useState(null);
  const [integrations, setIntegrations] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Se vuelve a pedir al cerrar la ruedita: ahí se cambia el LLM por rol.
  useEffect(() => {
    if (settingsOpen) return;
    getConfig()
      .then(setCfg)
      .catch(() => setCfg({ llm: { error: "no se pudo cargar" } }));
    getIntegrations()
      .then(setIntegrations)
      .catch(() => setIntegrations({ sections: [] }));
  }, [settingsOpen]);

  const llm = cfg?.llm;
  const integrationById = Object.fromEntries((integrations?.sections || []).map((section) => [section.id, section]));
  const github = integrationById.github;
  const jira = integrationById.jira;
  const confluence = integrationById.confluence;
  const providerText =
    llm && !llm.error
      ? llm.mixed
        ? "mixto (ver Configuración)"
        : `${llm.provider} · ${llm.model}`
      : "LangChain/LangGraph no instalado (solo replay disponible)";

  return (
    <>
      <div className="brand-strip" />
      <header className="flex flex-wrap items-center gap-3 border-b border-border bg-panel px-6 py-3.5">
        <CixMark />
        <div className="flex flex-col">
          <div className="flex items-center gap-2">
            <h1 className="m-0 text-base font-extrabold tracking-tight text-accent">SDLC Agent Loop</h1>
            <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
              Centro de InnovaCXión · BCP
            </span>
          </div>
          <span className="text-xs text-muted-foreground">
            Spec-Driven Development · Constitution → Specify → Plan → Tasks → Implement → Review → Deploy
          </span>
        </div>
        <div className="flex-1" />
        <Badge>{cfg ? providerText : "cargando proveedor…"}</Badge>
        <Badge variant={llm?.langsmith_enabled ? "on" : "default"}>
          LangSmith: {llm?.langsmith_enabled ? "on" : "off"}
        </Badge>
        <Badge variant={llm?.langfuse_enabled ? "on" : "default"}>
          Langfuse: {llm?.langfuse_enabled ? "on" : "off"}
        </Badge>
        <Badge variant={github?.active ? "on" : "default"} title={github?.reasons?.join(" · ")}>
          GitHub: {github ? (github.active ? "on" : "off") : "…"}
        </Badge>
        <Badge variant={jira?.active ? "on" : "default"} title={jira?.reasons?.join(" · ")}>
          Jira: {jira ? (jira.active ? "on" : "off") : "…"}
        </Badge>
        <Badge variant={confluence?.active ? "on" : "default"} title={confluence?.reasons?.join(" · ")}>
          Confluence: {confluence ? (confluence.active ? "on" : "off") : "…"}
        </Badge>
        <button
          type="button"
          onClick={() => setSettingsOpen(true)}
          title="Configuración"
          className="flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-panel-2 hover:text-foreground"
        >
          <Settings className="size-4" />
        </button>
      </header>
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
}
