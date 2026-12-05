import { BUILTIN, pipelineOrder } from "./CustomRolesCard";
import { cn } from "../lib/utils";
import { PHASE_AVATAR } from "../state/runReducer";

const MANDATORY = ["product_owner", "developer", "qa_security"];

// La cadena del equipo de un workspace, en el orden en que corre: los roles
// fijos activos y, intercalados, sus roles extra. `onSelect(id)` vuelve
// clicable cada rol (para ir a editarlo).
export default function TeamChain({ project, onSelect, size = "md" }) {
  if (!project) return null;
  const active = [...new Set([...MANDATORY, ...(project.active_roles || [])])];
  const customs = project.config?.pipeline?.custom_roles || [];
  const order = pipelineOrder(customs, active);
  const small = size === "sm";
  return (
    <ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0">
      {order.map((id, i) => {
        const builtin = BUILTIN.find((b) => b.id === id);
        const custom = customs.find((c) => c.id === id);
        const name = builtin?.name || custom?.nombre || id;
        const Tag = onSelect ? "button" : "span";
        return (
          <li key={id} className="flex items-center gap-1">
            {i > 0 && <span className="text-[11px] text-muted-foreground">→</span>}
            <Tag
              type={onSelect ? "button" : undefined}
              onClick={onSelect ? () => onSelect(custom ? "pipeline" : "roles", id) : undefined}
              title={custom ? (custom.tipo === "gate" ? "Gate del workspace" : "Rol extra del workspace") : undefined}
              className={cn(
                "flex items-center gap-1 rounded-full border px-2 py-0.5",
                small ? "text-[10.5px]" : "text-[11.5px]",
                custom
                  ? "border-dashed border-[var(--color-phase-custom)] text-[var(--color-phase-custom)]"
                  : "border-border bg-panel text-foreground",
                onSelect && "hover:border-accent hover:text-accent"
              )}
              style={builtin ? { borderColor: `color-mix(in srgb, var(--color-phase-${id}) 45%, transparent)` } : undefined}
            >
              <span aria-hidden="true">{builtin ? PHASE_AVATAR[id] : custom?.tipo === "gate" ? "🛂" : "🧩"}</span>
              {name}
            </Tag>
          </li>
        );
      })}
    </ol>
  );
}
