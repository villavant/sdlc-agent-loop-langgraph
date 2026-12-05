import { Card } from "./ui/card";
import { cn } from "../lib/utils";
import { BUILTIN, pipelineOrder } from "./CustomRolesCard";
import { PHASE_AVATAR } from "../state/runReducer";

const MANDATORY = ["product_owner", "developer", "qa_security"];

// Qué hace cada fase fija y qué deja.
const BUILTIN_INFO = {
  specify: { does: "Convierte el pedido en requisitos (RF) y criterios de aceptación.", gives: "REQUIREMENTS.md" },
  plan: { does: "Decide componentes y arquitectura, con sus ADR.", gives: "ARCHITECTURE.md" },
  tasks: { does: "Parte el trabajo en tareas trazables a cada RF.", gives: "TASKS.md" },
  implement: { does: "Escribe el código y sus tests, que se corren en el sandbox.", gives: "código + tests" },
  review: { does: "Revisa calidad y seguridad. Si bloquea, vuelve a Developer.", gives: "QA_SECURITY.md", gate: true },
  deploy: { does: "Arma el checklist de despliegue (simulado).", gives: "DEPLOYMENT.md" },
};

// Antes de la primera corrida en vivo: lo que va a pasar al pulsar Iniciar,
// fase por fase, con el equipo real del workspace (incluidos sus roles extra).
export default function PipelinePreview({ project, brainRef }) {
  const active = project ? [...new Set([...MANDATORY, ...(project.active_roles || [])])] : BUILTIN.map((b) => b.role);
  const customs = project?.config?.pipeline?.custom_roles || [];
  const order = pipelineOrder(customs, active);

  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Qué pasa al iniciar</h2>
        <span className="text-[11px] text-muted-foreground">
          Lo verás en vivo aquí: el chat de los agentes, sus archivos y los guardrails.
        </span>
      </div>
      <ol className="m-0 grid list-none gap-2 p-0 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {order.map((id, i) => {
          const builtin = BUILTIN.find((b) => b.id === id);
          const custom = customs.find((c) => c.id === id);
          const info = builtin
            ? BUILTIN_INFO[id]
            : {
                does: custom?.instrucciones ? custom.instrucciones.slice(0, 110) + (custom.instrucciones.length > 110 ? "…" : "") : "Rol extra del workspace.",
                gives: custom?.entrega,
                gate: custom?.tipo === "gate",
              };
          const gotBrain = brainRef && ["specify", "plan", "review", "deploy"].includes(id);
          return (
            <li
              key={id}
              className={cn(
                "relative flex flex-col gap-1 rounded-lg border bg-panel-2 p-2.5",
                custom ? "border-dashed border-[var(--color-phase-custom)]" : "border-border"
              )}
              style={builtin ? { borderTop: `3px solid var(--color-phase-${id})` } : undefined}
            >
              <div className="flex items-center gap-1.5">
                <span className="text-[10.5px] font-bold tabular-nums text-muted-foreground">{i + 1}</span>
                <span aria-hidden="true">{builtin ? PHASE_AVATAR[id] : info.gate ? "🛂" : "🧩"}</span>
                <span className="truncate text-[12.5px] font-semibold text-foreground">{builtin?.name || custom?.nombre || id}</span>
              </div>
              <p className="m-0 text-[11.5px] leading-snug text-muted-foreground">{info.does}</p>
              <div className="mt-auto flex flex-wrap gap-1 pt-1">
                {info.gives && (
                  <span className="rounded border border-border bg-panel px-1.5 py-px font-mono text-[10.5px] text-foreground">{info.gives}</span>
                )}
                {info.gate && <span className="rounded bg-warn/15 px-1.5 py-px text-[10.5px] font-semibold text-warn">gate</span>}
                {gotBrain && <span className="rounded bg-accent/10 px-1.5 py-px text-[10.5px] font-semibold text-accent">{brainRef}</span>}
              </div>
            </li>
          );
        })}
      </ol>
      {brainRef && (
        <p className="m-0 mt-2 text-[11px] text-muted-foreground">
          Specify, Plan, Review y Deploy reciben {brainRef} como contexto. Si la integración tiene activa la devolución, al terminar el resultado vuelve al cerebro como un Entregable pendiente de revisión.
        </p>
      )}
    </Card>
  );
}
