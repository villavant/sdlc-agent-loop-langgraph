import { useEffect, useMemo, useRef, useState } from "react";
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { Card } from "./ui/card";
import { Badge } from "./ui/badge";
import { REL_LABEL } from "../lib/relations";
import { COLOR_HEX, subsetGraph } from "../lib/graphStyle";
import { GraphControls, GroupLegend, toggleIn } from "./GraphFilters";

const W = 860;
const H = 540;
const COLOR = COLOR_HEX;
const LABEL = {
  concepto: "Concepto", modulo: "Sistema", corrida: "Corrida", fuente: "Fuente", requisito: "Requisito",
  criterio: "Criterio", componente: "Componente", decision: "ADR", tarea: "Tarea", test: "Test", hallazgo: "Hallazgo",
};

// Layout estático: se corre la simulación a "mano" hasta estabilizar y se
// renderiza una sola vez. Evita re-renders por tick y es determinista.
function layout(nodes, edges) {
  const ns = nodes.map((n) => ({ ...n }));
  const es = edges.map((e) => ({ ...e }));
  const sim = forceSimulation(ns)
    .force("link", forceLink(es).id((d) => d.id).distance(46).strength(0.7))
    .force("charge", forceManyBody().strength(-95))
    .force("center", forceCenter(W / 2, H / 2))
    .force("x", forceX(W / 2).strength(0.05))
    .force("y", forceY(H / 2).strength(0.07))
    .force("collide", forceCollide(15))
    .stop();
  for (let i = 0; i < 320; i++) sim.tick();
  return { ns, es };
}

export default function KnowledgeGraph({ graph, runs }) {
  const [run, setRun] = useState("");
  const [showConcepts, setShowConcepts] = useState(true);
  const [hidden, setHidden] = useState(() => new Set());
  const [onlyGaps, setOnlyGaps] = useState(false);
  const [selected, setSelected] = useState(null);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const drag = useRef(null);

  const { ns, es } = useMemo(() => {
    const { nodes, edges } = subsetGraph(graph, run, showConcepts, { hidden, onlyGaps });
    return layout(nodes, edges);
  }, [graph, run, showConcepts, hidden, onlyGaps]);

  // encuadrar todo el grafo al cambiar de corrida o de filtro
  useEffect(() => {
    if (!ns.length) return;
    const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y);
    const [x0, x1, y0, y1] = [Math.min(...xs) - 30, Math.max(...xs) + 30, Math.min(...ys) - 30, Math.max(...ys) + 30];
    const k = Math.min(2.2, W / (x1 - x0), H / (y1 - y0));
    setView({ k, x: (W - (x1 + x0) * k) / 2, y: (H - (y1 + y0) * k) / 2 });
  }, [ns]);

  const byId = useMemo(() => Object.fromEntries(ns.map((n) => [n.id, n])), [ns]);
  const neighbors = useMemo(() => {
    const m = {};
    es.forEach((e) => {
      const s = e.source.id ?? e.source;
      const t = e.target.id ?? e.target;
      (m[s] ||= new Set()).add(t);
      (m[t] ||= new Set()).add(s);
    });
    return m;
  }, [es]);
  const sel = selected && byId[selected];
  const gapCount = ns.filter((n) => n.gaps.length).length;

  const onWheel = (e) => {
    e.preventDefault();
    const k = Math.min(3, Math.max(0.5, view.k * (e.deltaY < 0 ? 1.12 : 1 / 1.12)));
    setView((v) => ({ ...v, k }));
  };
  const onDown = (e) => {
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
  };
  const onMove = (e) => {
    if (!drag.current) return;
    setView((v) => ({ ...v, x: drag.current.vx + (e.clientX - drag.current.x), y: drag.current.vy + (e.clientY - drag.current.y) }));
  };
  const onUp = () => (drag.current = null);

  return (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <GraphControls
          graph={graph}
          run={run}
          onRun={(r) => { setRun(r); setSelected(null); }}
          runs={runs}
          showConcepts={showConcepts}
          onShowConcepts={setShowConcepts}
          onlyGaps={onlyGaps}
          onOnlyGaps={setOnlyGaps}
        />
        <span className="ml-auto text-[12px] text-muted-foreground">
          {ns.length} nodos · {es.length} relaciones · <span className={gapCount ? "text-err" : ""}>{gapCount} con huecos</span>
        </span>
      </div>

      <Card className="!p-0 overflow-hidden">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="block h-auto w-full cursor-grab touch-none bg-background active:cursor-grabbing"
          onWheel={onWheel}
          onMouseDown={onDown}
          onMouseMove={onMove}
          onMouseUp={onUp}
          onMouseLeave={onUp}
          role="img"
          aria-label="Grafo de conocimiento"
        >
          <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
            {es.map((e, i) => {
              const s = e.source, t = e.target;
              const dim = sel && s.id !== sel.id && t.id !== sel.id;
              return <line key={i} x1={s.x} y1={s.y} x2={t.x} y2={t.y} stroke="var(--color-border)" strokeWidth={dim ? 0.6 : 1.4} opacity={dim ? 0.35 : 0.9} />;
            })}
            {ns.map((n) => {
              const r = 5 + Math.min(9, n.degree * 0.9);
              const dim = sel && n.id !== sel.id && !neighbors[sel.id]?.has(n.id);
              return (
                <g key={n.id} opacity={dim ? 0.25 : 1} onClick={(e) => { e.stopPropagation(); setSelected(n.id); }} className="cursor-pointer">
                  <circle cx={n.x} cy={n.y} r={r} fill={COLOR[n.tipo] || "#888"} stroke={n.gaps.length ? "var(--color-err)" : sel?.id === n.id ? "var(--color-accent)" : "transparent"} strokeWidth={n.gaps.length ? 2.4 : 2} />
                  <text x={n.x} y={n.y + r + 9} textAnchor="middle" fontSize="8" fill="var(--color-muted-foreground)" style={{ pointerEvents: "none" }}>
                    {n.codigo.length > 22 ? `${n.codigo.slice(0, 21)}…` : n.codigo}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>
      </Card>

      <GroupLegend hidden={hidden} onToggle={(g) => setHidden((h) => toggleIn(h, g))} />

      {sel && (
        <Card>
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="font-mono text-[12px] font-semibold text-accent">{sel.codigo}</span>
            <Badge>{LABEL[sel.tipo] || sel.tipo}</Badge>
            {sel.gaps.map((g) => <Badge key={g} variant="err">{g}</Badge>)}
          </div>
          <p className="mt-1.5 text-[13px] text-muted-foreground">{sel.definicion}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {es
              .filter((e) => e.source.id === sel.id || e.target.id === sel.id)
              .map((e, i) => {
                const out = e.source.id === sel.id;
                const other = out ? e.target : e.source;
                return (
                  <button key={i} type="button" onClick={() => setSelected(other.id)} className="rounded-full border border-border bg-panel-2 px-2 py-0.5 text-[11px] text-muted-foreground hover:border-accent hover:text-foreground">
                    {out ? `${REL_LABEL[e.rel] || e.rel} → ${other.codigo}` : `← ${other.codigo} (${REL_LABEL[e.rel] || e.rel})`}
                  </button>
                );
              })}
          </div>
        </Card>
      )}
    </div>
  );
}
