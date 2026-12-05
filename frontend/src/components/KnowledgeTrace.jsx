import { useEffect, useMemo, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { Card } from "./ui/card";
import { Badge } from "./ui/badge";
import { cn } from "../lib/utils";
import { REL_LABEL } from "../lib/relations";
import { shortTitle } from "../lib/runLabel";

// Recorrido de un requisito: de qué componentes, tareas, tests y hallazgos
// está hecho. Se lee de izquierda a derecha, como el recorrido del Cerebro
// CIX; una columna vacía es un hueco de cobertura.

const LANES = [
  { id: "requisito", title: "Requisito", empty: "" },
  { id: "componente", title: "Componentes", empty: "Ningún componente lo cubre" },
  { id: "tarea", title: "Tareas", empty: "Ninguna tarea lo implementa" },
  { id: "test", title: "Tests", empty: "Ningún test lo verifica" },
  { id: "hallazgo", title: "Hallazgos de QA", empty: "Sin hallazgos", ok: true },
];

function buildIndex(sections) {
  const byId = {};
  for (const s of sections) for (const t of s.terminos) byId[t.id] = { ...t, tipo: s.tipo };
  return byId;
}

const incoming = (term, rel, tipo, byId) =>
  term.entrantes.filter((c) => c.rel === rel && byId[c.id]?.tipo === tipo).map((c) => byId[c.id]);

function uniq(list) {
  const seen = new Set();
  return list.filter((t) => t && !seen.has(t.id) && seen.add(t.id));
}

function trace(rf, byId) {
  const criterios = incoming(rf, "criterio_de", "criterio", byId);
  const cmps = uniq([
    ...incoming(rf, "cubre", "componente", byId),
    ...rf.salientes.filter((c) => byId[c.id]?.tipo === "componente").map((c) => byId[c.id]),
  ]);
  let tareas = uniq(incoming(rf, "cubre", "tarea", byId));
  let viaCmp = false;
  if (!tareas.length && cmps.length) {
    tareas = uniq(cmps.flatMap((c) => incoming(c, "implementa", "tarea", byId)));
    viaCmp = tareas.length > 0;
  }
  const tests = uniq([rf, ...tareas].flatMap((t) => incoming(t, "verifica", "test", byId)));
  const hallazgos = uniq([rf, ...tareas].flatMap((t) => incoming(t, "afecta", "hallazgo", byId)));
  return { criterios, lanes: { requisito: [rf], componente: cmps, tarea: tareas, test: tests, hallazgo: hallazgos }, viaCmp };
}

function NodeCard({ term, selected, onSelect }) {
  const gaps = term.gaps || [];
  return (
    <button
      type="button"
      onClick={() => onSelect(term)}
      title={term.definicion}
      className={cn(
        "w-full rounded-md border bg-panel px-2 py-1.5 text-left transition-colors hover:border-accent",
        selected ? "border-accent ring-1 ring-accent" : gaps.length ? "border-err" : "border-border"
      )}
    >
      <div className="flex items-center gap-1.5">
        <span className="font-mono text-[11px] font-semibold text-accent">{term.tipo === "test" ? "test" : term.codigo}</span>
        {gaps.length > 0 && <AlertTriangle className="size-3 text-err" />}
      </div>
      <div className="line-clamp-2 text-[11.5px] leading-snug text-foreground">
        {term.tipo === "test" ? term.titulo || term.codigo : term.titulo || term.definicion}
      </div>
    </button>
  );
}

export default function KnowledgeTrace({ data }) {
  const byId = useMemo(() => buildIndex(data.sections), [data]);
  const corridas = data.sections.find((s) => s.tipo === "corrida")?.terminos || [];
  const requisitos = data.sections.find((s) => s.tipo === "requisito")?.terminos || [];
  const runsWithRf = corridas.filter((c) => requisitos.some((r) => r.run === c.run));
  const [run, setRun] = useState("");
  const [rfId, setRfId] = useState("");
  const [selected, setSelected] = useState(null);

  // por defecto, la corrida más reciente con requisitos
  useEffect(() => {
    const latest = [...runsWithRf].sort((a, b) => (b.run || "").localeCompare(a.run || ""))[0];
    setRun((prev) => (runsWithRf.some((c) => c.run === prev) ? prev : latest?.run || ""));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  const rfs = requisitos.filter((r) => r.run === run);
  useEffect(() => {
    setRfId((prev) => (rfs.some((r) => r.id === prev) ? prev : rfs[0]?.id || ""));
    setSelected(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, data]);

  const rf = byId[rfId];
  const t = rf ? trace(rf, byId) : null;
  // estado de cobertura de cada RF de la corrida, para la lista de la izquierda
  const coverage = (r) => {
    const { lanes } = trace(byId[r.id], byId);
    const missing = ["componente", "tarea", "test"].filter((k) => !lanes[k].length).length;
    return missing === 0 && !(r.gaps || []).length ? "ok" : missing >= 2 ? "err" : "warn";
  };

  if (!runsWithRf.length)
    return <Card className="text-sm text-muted-foreground">Ninguna corrida de este vault tiene requisitos con IDs todavía.</Card>;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
        Corrida:
        <select
          value={run}
          onChange={(e) => setRun(e.target.value)}
          className="h-9 max-w-[520px] rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground"
        >
          {runsWithRf.map((c) => (
            <option key={c.id} value={c.run}>
              {c.codigo} · {shortTitle(c.titulo || c.definicion || "", 70)}
            </option>
          ))}
        </select>
        <span className="ml-auto">Una columna en rojo es un hueco de cobertura.</span>
      </div>

      <div className="grid gap-3 lg:grid-cols-[220px_1fr]">
        <Card className="!p-2">
          <div className="mb-1 px-1 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">Requisitos · {rfs.length}</div>
          <div className="flex max-h-[520px] flex-col gap-1 overflow-y-auto">
            {rfs.map((r) => {
              const c = coverage(r);
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => {
                    setRfId(r.id);
                    setSelected(null);
                  }}
                  className={cn(
                    "flex items-start gap-1.5 rounded-md px-2 py-1.5 text-left text-[11.5px] hover:bg-panel-2",
                    r.id === rfId && "bg-accent/10"
                  )}
                >
                  <span
                    className={cn("mt-1 size-2 shrink-0 rounded-full", { ok: "bg-ok", warn: "bg-warn", err: "bg-err" }[c])}
                    title={{ ok: "Cubierto", warn: "Cobertura parcial", err: "Casi sin cobertura" }[c]}
                  />
                  <span>
                    <span className="font-mono font-semibold text-accent">{r.codigo}</span>{" "}
                    <span className="text-foreground">{shortTitle(r.titulo || r.definicion || "", 60)}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </Card>

        {t && (
          <div className="flex flex-col gap-3">
            <div className="grid gap-2 md:grid-cols-5">
              {LANES.map((lane) => {
                const items = t.lanes[lane.id];
                const gap = !items.length && !lane.ok;
                return (
                  <div
                    key={lane.id}
                    className={cn(
                      "flex max-h-[440px] min-h-[140px] flex-col gap-1.5 overflow-y-auto rounded-lg border p-2",
                      gap ? "border-dashed border-err bg-err/5" : "border-border bg-panel-2"
                    )}
                  >
                    <div className="flex items-baseline justify-between">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">{lane.title}</span>
                      <span className="text-[10.5px] tabular-nums text-muted-foreground">{items.length || ""}</span>
                    </div>
                    {lane.id === "tarea" && t.viaCmp && (
                      <span className="text-[10px] text-muted-foreground">vía sus componentes</span>
                    )}
                    {items.map((term) => (
                      <NodeCard key={term.id} term={term} selected={selected?.id === term.id} onSelect={setSelected} />
                    ))}
                    {!items.length && (
                      <span className={cn("text-[11px]", gap ? "font-semibold text-err" : "text-muted-foreground")}>
                        {gap && "Hueco: "}
                        {lane.empty}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>

            <Card className="!py-3">
              {(() => {
                const term = selected || rf;
                const rels = [
                  ...term.salientes.map((c) => `${REL_LABEL[c.rel] || c.rel} → ${c.codigo}`),
                  ...term.entrantes.map((c) => `← ${c.codigo} (${REL_LABEL[c.rel] || c.rel})`),
                ];
                return (
                  <div className="flex flex-col gap-1.5">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="font-mono text-[12px] font-semibold text-accent">{term.codigo}</span>
                      {term.titulo && term.titulo !== term.codigo && (
                        <span className="text-[13.5px] font-semibold text-foreground">{term.titulo}</span>
                      )}
                      {(term.gaps || []).map((g) => (
                        <Badge key={g} variant="err">{g}</Badge>
                      ))}
                    </div>
                    <p className="m-0 text-[12.5px] leading-relaxed text-muted-foreground">{term.definicion}</p>
                    {term === rf && t.criterios.length > 0 && (
                      <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-[12px]">
                        {t.criterios.map((c) => (
                          <li key={c.id}>
                            <span className="font-mono font-semibold text-accent">{c.codigo}</span>{" "}
                            <span className="text-foreground">{c.definicion || c.titulo}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {term !== rf && rels.length > 0 && (
                      <div className="text-[11px] text-muted-foreground">{rels.slice(0, 12).join(" · ")}</div>
                    )}
                  </div>
                );
              })()}
            </Card>
          </div>
        )}
      </div>
    </div>
  );
}
