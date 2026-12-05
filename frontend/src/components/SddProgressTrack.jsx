import { PHASES, phaseColor } from "../state/runReducer";
import { cn } from "../lib/utils";
import { PhaseOrb } from "../lib/orbs";

// Las fases de la corrida en orden: las 6 fijas y, intercalados, los roles
// personalizados del workspace (llegan en run_start.pipeline).
export default function SddProgressTrack({ steps, phases = PHASES }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {phases.map((p) => {
        const state = steps[p.id];
        return (
          <div
            key={p.id}
            className={cn(
              "flex-1 basis-[90px] rounded-[10px] border border-border bg-panel-2 px-1.5 py-2.5 text-center text-xs text-muted-foreground transition-all",
              p.custom && "border-dashed",
              state === "active" && "text-foreground shadow-[0_0_14px_-6px_var(--phase-color)]",
              state === "done" && "border-ok text-ok",
              state === "error" && "border-err text-err"
            )}
            style={{
              "--phase-color": phaseColor(p.id),
              borderColor: state === "active" ? phaseColor(p.id) : undefined,
            }}
            title={p.custom ? `Rol del workspace${p.tipo === "gate" ? " (gate)" : ""}` : undefined}
          >
            <div className="flex items-center justify-center gap-1.5 font-semibold">
              {state === "active" && <PhaseOrb phase={p.id} size={20} />}
              {p.name}
            </div>
            <div className="text-[10px] opacity-80">{p.custom ? (p.tipo === "gate" ? "gate del workspace" : "rol del workspace") : p.sdd}</div>
          </div>
        );
      })}
    </div>
  );
}
