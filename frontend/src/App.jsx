import { useState } from "react";
import {
  Radio,
  History,
  Share2,
  SlidersHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";
import Header from "./components/Header";
import RunForm from "./components/RunForm";
import KnowledgeView from "./components/KnowledgeView";
import RunHistory from "./components/RunHistory";
import RunDetail from "./components/RunDetail";
import RunLayout from "./components/RunLayout";
import WorkspaceStudio from "./components/WorkspaceStudio";
import AccessGate from "./components/AccessGate";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs";
import WorkspaceSwitcher from "./components/WorkspaceSwitcher";
import { useLiveRun } from "./state/useLiveRun";
import { startRun } from "./api";

const NAV_ITEMS = [
  // el orden del menú es el de trabajo: primero se configura el workspace, después se ejecuta
  { value: "workspace", label: "Workspace", icon: SlidersHorizontal },
  { value: "live", label: "Ejecutar", icon: Radio },
  { value: "history", label: "Historial", icon: History },
  { value: "knowledge", label: "Conocimiento", icon: Share2 },
];

const SIDEBAR_COLLAPSED_KEY = "sdlc-dashboard:sidebar-collapsed";
const WORKSPACE_KEY = "sdlc-dashboard:workspace";

export default function App() {
  return (
    <AccessGate>
      <Dashboard />
    </AccessGate>
  );
}

function Dashboard() {
  // `#conocimiento`/`#historial`/`#configuracion` abren directo esa pestaña
  // (útil para enlazarlas en la demo)
  const [tab, setTab] = useState(() => {
    const hash = window.location.hash;
    if (hash.startsWith("#conocimiento")) return "knowledge";
    if (hash === "#historial") return "history";
    if (hash === "#workspace") return "workspace";
    if (hash === "#ejecutar") return "live";
    // sin workspace elegido todavía, se empieza por elegir o crear uno
    try {
      const params = new URLSearchParams(window.location.search);
      return params.get("ws") || localStorage.getItem(WORKSPACE_KEY) ? "live" : "workspace";
    } catch {
      return "live";
    }
  });
  // Workspace en el que trabaja este navegador: define qué corrida en vivo se
  // ve, a qué workspace van las corridas nuevas y cuál se configura. Se
  // recuerda entre recargas para que el grupo no lo elija cada vez.
  // `?ws=<id>` en la URL lo preselecciona: sirve para pasarle a cada grupo su enlace.
  const [projectId, setProjectIdState] = useState(() => {
    try {
      const fromUrl = new URLSearchParams(window.location.search).get("ws");
      if (fromUrl) localStorage.setItem(WORKSPACE_KEY, fromUrl);
      return fromUrl || localStorage.getItem(WORKSPACE_KEY) || "";
    } catch {
      return "";
    }
  });
  // Sube cada vez que un workspace se crea o se edita: quien lista workspaces recarga.
  const [projectsVersion, setProjectsVersion] = useState(0);
  const setProjectId = (id) => {
    setProjectIdState(id || "");
    try {
      localStorage.setItem(WORKSPACE_KEY, id || "");
    } catch {
      // best-effort
    }
  };
  const bumpProjects = () => setProjectsVersion((v) => v + 1);
  const [historyRunId, setHistoryRunId] = useState(null);
  // "Repetir" desde el Historial: el requerimiento viaja a Ejecutar (nonce = cada clic cuenta).
  const [prefill, setPrefill] = useState(null);
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
    } catch {
      return false;
    }
  });
  const live = useLiveRun(projectId);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        // best-effort: preferencia de UI, no estado crítico
      }
      return next;
    });
  };

  return (
    <>
      <Header />
      <div className="flex flex-1 overflow-hidden">
        <Tabs
          value={tab}
          onValueChange={(value) => {
            setTab(value);
            if (value === "history") setHistoryRunId(null);
          }}
          orientation="vertical"
          className="flex flex-1 overflow-hidden"
        >
          <TabsList
            className={`mb-0 flex shrink-0 flex-col items-stretch gap-1 border-r border-border bg-panel p-2 transition-[width] duration-200 ${
              collapsed ? "w-[56px]" : "w-[212px]"
            }`}
          >
            <div className={`mb-1 flex items-center ${collapsed ? "justify-center" : "justify-between pl-3"}`}>
              {!collapsed && (
                <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">Menú</span>
              )}
              <button
                type="button"
                onClick={toggleCollapsed}
                title={collapsed ? "Expandir menú" : "Colapsar menú"}
                aria-label={collapsed ? "Expandir menú" : "Colapsar menú"}
                className="flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-panel-2 hover:text-foreground"
              >
                {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
              </button>
            </div>
            <WorkspaceSwitcher
              projectId={projectId}
              onChange={setProjectId}
              projectsVersion={projectsVersion}
              collapsed={collapsed}
              onCreate={() => setTab("workspace")}
            />
            {NAV_ITEMS.map(({ value, label, icon: Icon }) => (
              <TabsTrigger
                key={value}
                value={value}
                title={label}
                className={`flex items-center gap-2.5 justify-start rounded-md border-0 bg-transparent px-3 py-2.5 text-left text-sm font-medium text-muted-foreground hover:bg-panel-2 hover:text-foreground data-[state=active]:border-0 ${
                  collapsed ? "justify-center px-0" : ""
                }`}
              >
                <Icon className="size-4 shrink-0" />
                {!collapsed && <span className="truncate">{label}</span>}
              </TabsTrigger>
            ))}
          </TabsList>

          {/* `relative`: ancla los elementos absolute de adentro (p. ej. el texto sr-only de
              AnimatedCounter). Sin esto se posicionan respecto de <body>, estiran el documento
              y la ventana entera scrollea dejando la barra lateral cortada. */}
          <div className="relative flex-1 overflow-y-auto p-[22px]">
            <div className="mx-auto flex max-w-[1500px] flex-col gap-[18px]">
              <TabsContent value="live" className="flex flex-col gap-[18px]">
                <RunForm
                  status={live.status}
                  running={live.running}
                  projectId={projectId}
                  onProjectChange={setProjectId}
                  projectsVersion={projectsVersion}
                  onConfigure={() => setTab("workspace")}
                  prefill={prefill}
                  hasRun={Boolean(live.runId)}
                />
                {live.runId && <RunLayout run={live} live />}
              </TabsContent>

              <TabsContent value="workspace">
                <WorkspaceStudio
                  projectId={projectId}
                  onProjectChange={setProjectId}
                  projectsVersion={projectsVersion}
                  onProjectsChanged={bumpProjects}
                  onUsePreset={() => setTab("live")}
                />
              </TabsContent>

              <TabsContent value="history" className="flex flex-col gap-[18px]">
                {!historyRunId && (
                  <RunHistory
                    projectId={projectId}
                    onSelect={setHistoryRunId}
                    onRepeat={(run) => {
                      if (run.project_id) setProjectId(run.project_id);
                      setPrefill({ text: run.requirement, nonce: Date.now() });
                      setTab("live");
                    }}
                    onReplay={async (run) => {
                      // Replay: repite los eventos grabados, sin API key. Se ve en Ejecutar,
                      // en el workspace de la corrida original.
                      const pid = run.project_id || projectId;
                      if (pid) setProjectId(pid);
                      const { ok, data } = await startRun({
                        mode: "replay",
                        speed: 1,
                        source_run_id: run.run_id,
                        project_id: pid || null,
                      });
                      if (!ok) return window.alert(`No se pudo reproducir: ${data.error || "error desconocido"}`);
                      setTab("live");
                    }}
                  />
                )}
                {historyRunId && (
                  <RunDetail
                    runId={historyRunId}
                    onBack={() => setHistoryRunId(null)}
                    onContinued={(pid) => {
                      // la corrida nueva se ve en vivo, en el workspace de la original
                      setProjectId(pid);
                      setHistoryRunId(null);
                      setTab("live");
                    }}
                  />
                )}
              </TabsContent>

              <TabsContent value="knowledge">
                <KnowledgeView projectId={projectId} />
              </TabsContent>
            </div>
          </div>
        </Tabs>
      </div>
    </>
  );
}
