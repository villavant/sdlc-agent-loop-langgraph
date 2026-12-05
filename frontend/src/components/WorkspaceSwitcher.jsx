import { useEffect, useState } from "react";
import { FolderPlus, Layers } from "lucide-react";
import { getProjects } from "../api";
import { cn } from "../lib/utils";

const selectClass =
  "h-9 w-full rounded-md border border-border bg-panel-2 px-2 text-[12.5px] font-medium text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent";

// Workspace activo, arriba del menú: es el mismo para Ejecutar, Workspace,
// Historial y Conocimiento, así cada pantalla muestra lo de tu equipo.
export default function WorkspaceSwitcher({ projectId, onChange, projectsVersion, collapsed, onCreate }) {
  const [projects, setProjects] = useState([]);

  useEffect(() => {
    getProjects()
      .then((d) => setProjects(d.projects || []))
      .catch(() => {});
  }, [projectsVersion]);

  const current = projects.find((p) => p.id === projectId);

  if (collapsed) {
    return (
      <div
        className="mb-2 flex size-10 items-center justify-center self-center rounded-md border border-border bg-panel-2 text-[13px] font-bold text-accent"
        title={current ? `Workspace: ${current.name}` : "Sin workspace"}
      >
        {current ? current.name.slice(0, 2).toUpperCase() : <Layers className="size-4" />}
      </div>
    );
  }

  return (
    <div className="mb-2 flex flex-col gap-1.5 rounded-lg border border-border bg-background p-2">
      <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">Workspace</span>
      <select
        className={cn(selectClass, !current && "text-muted-foreground")}
        value={current ? projectId : ""}
        onChange={(e) => onChange(e.target.value)}
        aria-label="Workspace activo"
      >
        <option value="">Elige un workspace…</option>
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      {current ? (
        <span className="text-[10.5px] leading-snug text-muted-foreground">
          {current.run_count ? `${current.run_count} corrida(s)` : "Sin corridas todavía"}
          {current.config?.stack ? ` · ${current.config.stack}` : ""}
        </span>
      ) : (
        <button type="button" onClick={onCreate} className="flex items-center gap-1 text-[11px] text-accent hover:underline">
          <FolderPlus className="size-3" /> Crear uno nuevo
        </button>
      )}
    </div>
  );
}
