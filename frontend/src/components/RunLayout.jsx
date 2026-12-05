import { useEffect, useState } from "react";
import { Waypoints, MessagesSquare, FolderGit2, ShieldCheck, Layers, RefreshCw, MonitorPlay } from "lucide-react";
import SddProgressTrack from "./SddProgressTrack";
import LoopBanner from "./LoopBanner";
import BlockedBanner from "./BlockedBanner";
import InterventionPanel from "./InterventionPanel";
import HarnessPanel from "./HarnessPanel";
import ContextWindowViewer from "./ContextWindowViewer";
import AgentLoopDiagram from "./AgentLoopDiagram";
import ArtifactsList from "./ArtifactsList";
import PreviewPanel from "./PreviewPanel";
import ChatPane from "./ChatPane";
import { Card, CardTitle } from "./ui/card";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./ui/tabs";
import { cn } from "../lib/utils";

const SHOW_DETAILS_KEY = "sdlc-dashboard:chat-show-details";

function readShowDetails() {
  try {
    return localStorage.getItem(SHOW_DETAILS_KEY) === "1";
  } catch {
    return false;
  }
}

function Empty({ children }) {
  return (
    <Card>
      <div className="py-6 text-center text-[12px] text-muted-foreground">{children}</div>
    </Card>
  );
}

// Pestaña del panel lateral: contador y un punto de alerta para que un
// bloqueo o una aprobación pendiente no queden escondidos en otra pestaña.
function SideTab({ value, icon: Icon, label, count, alert }) {
  return (
    <TabsTrigger
      value={value}
      className="relative flex flex-1 items-center justify-center gap-1 px-2 py-1.5 text-[11.5px]"
    >
      <Icon className="size-3.5" />
      {label}
      {count > 0 && <span className="text-[10.5px] opacity-80">{count}</span>}
      {alert && (
        <span
          className={cn(
            "absolute -right-1 -top-1 size-2.5 rounded-full ring-2 ring-background",
            alert === "err" ? "bg-err" : "bg-warn"
          )}
        />
      )}
    </TabsTrigger>
  );
}

// Vista de una corrida (en vivo o del historial): fases arriba, el chat de
// los agentes como protagonista y la telemetría del harness en pestañas.
export default function RunLayout({ run, live = false, runId = null }) {
  const [side, setSide] = useState("harness");
  const [showDetails, setShowDetails] = useState(readShowDetails);

  const blocks = run.guardrails.filter((g) => g.action === "block").length;
  const denied = run.tools.filter((t) => t.denied).length;
  const approvalPending = live && run.approval?.pending;
  // En el historial una aprobación ya no se puede responder: no se muestra la barra.
  const approval = live ? run.approval : run.approval?.pending ? null : run.approval;

  // Una aprobación pendiente vive en la pestaña Harness: se abre sola.
  useEffect(() => {
    if (approvalPending) setSide("harness");
  }, [approvalPending]);

  function toggleDetails() {
    setShowDetails((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SHOW_DETAILS_KEY, next ? "1" : "0");
      } catch {
        // preferencia de UI, best-effort
      }
      return next;
    });
  }

  const previewRunId = runId || run.runId;
  const harnessEmpty =
    !run.guardrails.length && !run.tools.length && !run.usage.length && !run.contextQuality.length && !approval;

  return (
    <>
      <Card>
        <CardTitle className="flex items-center gap-1.5">
          <Waypoints className="size-3.5 text-accent" /> SDD — fases del pipeline
        </CardTitle>
        <SddProgressTrack steps={run.steps} phases={run.phases} />
        {run.loopBanner && <LoopBanner text={run.loopBanner} />}
        {run.blockedBanner && <BlockedBanner text={run.blockedBanner} />}
        {live && <InterventionPanel intervention={run.intervention} />}
      </Card>

      <div className="grid grid-cols-1 items-start gap-[18px] lg:grid-cols-[minmax(0,11fr)_minmax(400px,9fr)]">
        <Card className="flex flex-col lg:h-[calc(100vh-150px)] lg:min-h-[480px]">
          <CardTitle className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5">
              <MessagesSquare className="size-3.5 text-accent" /> Chat de los agentes
            </span>
            <label className="flex cursor-pointer items-center gap-1.5 text-[11px] font-normal normal-case tracking-normal">
              <input type="checkbox" className="accent-accent" checked={showDetails} onChange={toggleDetails} />
              Mostrar eventos técnicos
            </label>
          </CardTitle>
          <ChatPane
            chat={run.chat}
            typingPhase={run.typingPhase}
            showDetails={showDetails}
            onShowArtifacts={() => setSide("artifacts")}
            className="h-[60vh] lg:h-auto lg:flex-1"
          />
        </Card>

        <Tabs
          value={side}
          onValueChange={setSide}
          className="flex min-w-0 flex-col lg:sticky lg:top-0 lg:max-h-[calc(100vh-110px)]"
        >
          <TabsList className="mb-2.5 gap-1.5">
            <SideTab
              value="harness"
              icon={ShieldCheck}
              label="Harness"
              count={run.guardrails.length + run.tools.length}
              alert={approvalPending ? "warn" : blocks || denied ? "err" : null}
            />
            <SideTab value="context" icon={Layers} label="Contexto" count={run.contextWindows.length} />
            <SideTab value="artifacts" icon={FolderGit2} label="Artefactos" count={run.artifacts.length} />
            <SideTab value="preview" icon={MonitorPlay} label="Vista previa" />
            <SideTab value="loop" icon={RefreshCw} label="Loop" />
          </TabsList>
          <div className="min-h-0 overflow-y-auto">
            <TabsContent value="harness">
              {harnessEmpty ? (
                <Empty>Aquí aparecen guardrails, herramientas y consumo de tokens.</Empty>
              ) : (
                <HarnessPanel
                  guardrails={run.guardrails}
                  tools={run.tools}
                  usage={run.usage}
                  contextQuality={run.contextQuality}
                  approval={approval}
                />
              )}
            </TabsContent>
            <TabsContent value="context">
              {!run.contextWindows.length && !run.usage.length ? (
                <Empty>Aquí verás qué contexto recibe cada agente en cada llamada.</Empty>
              ) : (
                <ContextWindowViewer contextWindows={run.contextWindows} usage={run.usage} />
              )}
            </TabsContent>
            <TabsContent value="artifacts">
              {!run.artifacts.length ? (
                <Empty>Los archivos que generen los agentes aparecerán aquí.</Empty>
              ) : (
                <Card>
                  <CardTitle className="flex items-center gap-1.5">
                    <FolderGit2 className="size-3.5 text-accent" /> Artefactos generados · {run.artifacts.length}
                  </CardTitle>
                  <ArtifactsList artifacts={run.artifacts} />
                </Card>
              )}
            </TabsContent>
            <TabsContent value="preview">
              {!previewRunId || !run.artifacts.length ? (
                <Empty>Cuando los agentes generen código, aquí lo verás funcionando.</Empty>
              ) : (
                side === "preview" && <PreviewPanel runId={previewRunId} running={run.running} />
              )}
            </TabsContent>
            <TabsContent value="loop">
              <AgentLoopDiagram activeStep={run.loopStep} />
            </TabsContent>
          </div>
        </Tabs>
      </div>
    </>
  );
}
