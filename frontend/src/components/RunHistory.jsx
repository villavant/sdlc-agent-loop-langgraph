import { useEffect, useMemo, useState } from "react";
import { Eye, History, MonitorPlay, Play, Repeat, RotateCw, Search } from "lucide-react";
import { getProjects, getRuns } from "../api";
import { Card, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { cn } from "../lib/utils";
import { runOrdinals } from "../lib/runLabel";
import { PHASE_AVATAR, phaseColor, phaseName } from "../state/runReducer";

const STATUS = {
  complete: { label: "Completas", one: "completa", variant: "ok" },
  running: { label: "En curso", one: "en curso", variant: "warn" },
  blocked: { label: "Bloqueadas", one: "bloqueada", variant: "err" },
  failed: { label: "Fallidas", one: "fallida", variant: "err" },
};

// Mientras la pestaña está abierta, las corridas nuevas (o las que terminan)
// aparecen solas, sin salir y volver.
const REFRESH_MS = 10_000;

function fmtDate(iso) {
  try {
    return new Date(iso).toLocaleString("es-PE", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

const prettyId = (id) => {
  const name = phaseName(id);
  return name === id ? id.replace(/_/g, " ") : name;
};

// Estado que se pinta en cada ficha de fase. Una fase que quedó "activa" en una
// corrida que ya terminó es donde se cortó: se marca con el estado de la corrida.
function chipState(phase, runStatus) {
  if (phase.state !== "active" || runStatus === "running") return phase.state;
  return runStatus === "blocked" ? "blocked" : "failed";
}

const CHIP_CLASS = {
  done: "border-transparent text-foreground",
  active: "border-warn text-warn animate-pulse",
  failed: "border-err text-err",
  blocked: "border-err text-err",
};

function PhaseChips({ phases, status }) {
  if (!phases?.length) return null;
  return (
    <ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0">
      {phases.map((ph) => {
        const state = chipState(ph, status);
        return (
          <li
            key={ph.id}
            title={`${prettyId(ph.id)} · ${{ done: "terminó", active: "en curso", failed: "falló aquí", blocked: "se bloqueó aquí" }[state]}`}
            className={cn("flex items-center gap-1 rounded-full border px-1.5 py-px text-[10.5px]", CHIP_CLASS[state])}
            style={state === "done" ? { background: `color-mix(in srgb, ${phaseColor(ph.id)} 16%, transparent)` } : undefined}
          >
            <span aria-hidden="true">{PHASE_AVATAR[ph.id] || "🧩"}</span>
            {prettyId(ph.id)}
          </li>
        );
      })}
    </ol>
  );
}

export default function RunHistory({ projectId, onSelect, onRepeat, onReplay }) {
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [workspaceNames, setWorkspaceNames] = useState({});
  // Por defecto, el workspace activo; "todos" para ver las de todos los grupos.
  const [allWorkspaces, setAllWorkspaces] = useState(!projectId);
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");

  function refresh() {
    return getRuns()
      .then((d) => setRuns(d.runs || []))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    refresh();
    getProjects()
      .then((d) => setWorkspaceNames(Object.fromEntries((d.projects || []).map((p) => [p.id, p.name]))))
      .catch(() => {});
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => setAllWorkspaces(!projectId), [projectId]);

  const ordinals = useMemo(() => runOrdinals(runs), [runs]);
  const inScope = allWorkspaces || !projectId ? runs : runs.filter((r) => r.project_id === projectId);
  const counts = useMemo(() => {
    const out = {};
    for (const r of inScope) out[r.status] = (out[r.status] || 0) + 1;
    return out;
  }, [inScope]);
  const q = query.trim().toLowerCase();
  const visible = inScope.filter(
    (r) =>
      (!status || r.status === status) &&
      (!q || (r.requirement || "").toLowerCase().includes(q) || (r.brain_ref || "").toLowerCase().includes(q) || `#${ordinals[r.run_id]}` === q)
  );
  const nameOf = (id) => workspaceNames[id] || id;
  const filterChip = (value, label, count) => (
    <button
      key={value || "all"}
      type="button"
      onClick={() => setStatus(value)}
      className={cn(
        "rounded-full border px-2.5 py-1 text-[11.5px]",
        status === value ? "border-accent bg-accent/10 font-semibold text-accent" : "border-border text-muted-foreground hover:text-foreground"
      )}
    >
      {label} <span className="tabular-nums">{count}</span>
    </button>
  );

  return (
    <Card>
      <CardTitle className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5">
          <History className="size-3.5 text-accent" />
          {allWorkspaces || !projectId ? "Corridas de todos los workspaces" : `Corridas de “${nameOf(projectId)}”`}
        </span>
        <span className="flex items-center gap-2 font-normal normal-case tracking-normal">
          {projectId && (
            <label className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
              <input type="checkbox" className="accent-accent" checked={allWorkspaces} onChange={(e) => setAllWorkspaces(e.target.checked)} />
              Ver todos los workspaces
            </label>
          )}
          <Button variant="ghost" size="sm" title="Actualizar" onClick={refresh}>
            <RotateCw className="size-3.5" />
          </Button>
        </span>
      </CardTitle>

      <div className="mb-3 flex flex-wrap items-center gap-1.5">
        {filterChip("", "Todas", inScope.length)}
        {Object.entries(STATUS).map(([value, s]) => (counts[value] ? filterChip(value, s.label, counts[value]) : null))}
        <span className="flex-1" />
        <div className="relative w-full max-w-[280px]">
          <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            className="h-8 pl-7 text-[12px]"
            placeholder="Buscar requerimiento, SOL o #n"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      {loading && <div className="text-[11.5px] text-muted-foreground">cargando…</div>}
      {!loading && !visible.length && (
        <div className="rounded-md border border-dashed border-border p-4 text-center text-[12px] text-muted-foreground">
          {runs.length ? "Ninguna corrida coincide con el filtro." : "Todavía no hay corridas registradas. Lanza la primera desde Ejecutar."}
        </div>
      )}

      <div className="flex flex-col gap-2">
        {visible.map((r) => {
          const s = STATUS[r.status];
          return (
            <div
              key={r.run_id}
              className={cn(
                "flex flex-col gap-1.5 rounded-lg border border-border bg-panel-2 px-3 py-2.5 text-xs",
                (r.status === "failed" || r.status === "blocked") && "border-l-[3px] border-l-err",
                r.status === "running" && "border-l-[3px] border-l-warn"
              )}
            >
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <span
                  className="shrink-0 rounded-md border border-accent px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-accent"
                  title="Número de corrida dentro de su workspace"
                >
                  #{ordinals[r.run_id]}
                </span>
                <button
                  type="button"
                  onClick={() => onSelect(r.run_id)}
                  className="min-w-[200px] flex-1 truncate text-left text-[12.5px] font-medium text-foreground hover:text-accent"
                  title={r.requirement}
                >
                  {r.requirement || r.run_id}
                </button>
                {r.brain_ref && <Badge title="Solución del Cerebro CIX">{r.brain_ref}</Badge>}
                {(allWorkspaces || !projectId) && r.project_id && <Badge>{nameOf(r.project_id)}</Badge>}
                <Badge variant={s?.variant || "default"}>{s?.one || r.status}</Badge>
              </div>
              <PhaseChips phases={r.phases} status={r.status} />
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="flex-1 text-[11px] text-muted-foreground">
                  {[
                    fmtDate(r.created_at),
                    r.provider && r.model ? `${r.provider} · ${r.model}` : null,
                    r.elapsed_seconds != null ? `${Math.round(r.elapsed_seconds)} s` : null,
                    r.artifact_count ? `${r.artifact_count} archivos` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                <Button size="sm" variant="ghost" onClick={() => onSelect(r.run_id)}>
                  <Eye className="size-3.5" /> Ver
                </Button>
                {r.status === "failed" && (
                  <Button size="sm" variant="secondary" onClick={() => onSelect(r.run_id)} title="Abre la corrida para retomarla donde se cortó">
                    <Play className="size-3.5" /> Continuar
                  </Button>
                )}
                {onRepeat && r.requirement && r.status !== "running" && (
                  <Button size="sm" variant="ghost" onClick={() => onRepeat(r)} title="Lleva el requerimiento a Ejecutar para lanzarlo de nuevo">
                    <Repeat className="size-3.5" /> Repetir
                  </Button>
                )}
                {onReplay && r.status !== "running" && (
                  <Button size="sm" variant="ghost" onClick={() => onReplay(r)} title="Reproduce la corrida grabada en Ejecutar, sin API key">
                    <MonitorPlay className="size-3.5" /> Reproducir
                  </Button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
