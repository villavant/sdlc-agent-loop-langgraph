import { useMemo } from "react";
import { GROUPS } from "../lib/graphStyle";
import { graphRunLabels } from "../lib/runLabel";

const selectClass = "h-9 max-w-[420px] rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground";

// Controles de la barra superior del grafo; compartidos por la vista 3D y la 2D.
export function GraphControls({ graph, run, onRun, runs, showConcepts, onShowConcepts, onlyGaps, onOnlyGaps }) {
  const labels = useMemo(() => graphRunLabels(graph), [graph]);
  return (
    <>
      <select value={run} onChange={(e) => onRun(e.target.value)} className={selectClass}>
        <option value="">Todas las corridas (grafo completo)</option>
        {runs.map((r) => (
          <option key={r} value={r} title={r}>{labels[r] || r}</option>
        ))}
      </select>
      <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
        <input type="checkbox" checked={showConcepts} onChange={(e) => onShowConcepts(e.target.checked)} /> incluir conceptos y sistema
      </label>
      <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
        <input type="checkbox" checked={onlyGaps} onChange={(e) => onOnlyGaps(e.target.checked)} /> solo con huecos de cobertura
      </label>
    </>
  );
}

// Leyenda de colores que además filtra: click en un grupo lo oculta o lo muestra.
export function GroupLegend({ hidden, onToggle }) {
  return (
    <div className="flex flex-wrap gap-2">
      {Object.entries(GROUPS).map(([id, g]) => {
        const off = hidden.has(id);
        return (
          <button
            key={id}
            type="button"
            onClick={() => onToggle(id)}
            title={off ? "Mostrar este grupo" : "Ocultar este grupo"}
            aria-pressed={!off}
            className={`inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-[11px] transition-opacity hover:border-accent ${off ? "text-muted-foreground opacity-50 line-through" : "text-foreground"}`}
          >
            <span className="inline-block size-2.5 rounded-full" style={{ background: g.color }} />
            {g.label}
          </button>
        );
      })}
      <span className="inline-flex items-center gap-1.5 px-1 text-[11px] text-muted-foreground">
        <span className="inline-block size-2.5 rounded-full border-2 border-err" /> con hueco de cobertura
      </span>
    </div>
  );
}

export const toggleIn = (set, id) => {
  const next = new Set(set);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
};
