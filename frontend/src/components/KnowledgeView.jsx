import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { getDictionary, getKnowledgeGraph, getKnowledgePage, getProjects } from "../api";
import { Card } from "./ui/card";
import { Badge } from "./ui/badge";
import { Input } from "./ui/input";
import { AnimatedCounter } from "./ui/animated-counter";
import { CodeBlock } from "./ui/code-block";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./ui/tabs";
import KnowledgeGraph from "./KnowledgeGraph";
import KnowledgeTrace from "./KnowledgeTrace";
import { hasWebGL } from "../lib/graphStyle";
import { ACCENT_HEX, Orb } from "../lib/orbs";

function Loading({ text }) {
  return (
    <Card className="flex flex-col items-center gap-3 py-10 text-sm text-muted-foreground">
      <Orb state="connecting" size={64} color={ACCENT_HEX} label={text} />
      {text}
    </Card>
  );
}

// three.js pesa: solo se descarga al abrir la pestaña Grafo.
const KnowledgeGraph3D = lazy(() => import("./KnowledgeGraph3D"));

// `#conocimiento/<id>` abre el grafo con ese nodo seleccionado (como `?term=` en el diccionario de referencia).
const hashNodeId = () => {
  const m = window.location.hash.match(/^#conocimiento\/(.+)$/);
  return m ? decodeURIComponent(m[1]) : null;
};

function GraphTab({ graph, runs }) {
  const [mode, setMode] = useState(hasWebGL() ? "3d" : "2d");
  const initialId = useMemo(hashNodeId, []);
  const setHash = (id) =>
    window.history.replaceState(null, "", id ? `#conocimiento/${encodeURIComponent(id)}` : "#conocimiento");
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2 text-[12px] text-muted-foreground">
        Vista:
        {["3d", "2d"].map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={`rounded-md border px-2.5 py-1 ${mode === m ? "border-accent text-foreground" : "border-border"}`}
          >
            {m.toUpperCase()}
          </button>
        ))}
        {mode === "3d" && !hasWebGL() && <span className="text-warn">Este navegador no tiene WebGL.</span>}
      </div>
      {mode === "3d" ? (
        <Suspense fallback={<Loading text="Cargando la vista 3D…" />}>
          <KnowledgeGraph3D graph={graph} runs={runs} initialId={initialId} onSelectId={setHash} />
        </Suspense>
      ) : (
        <KnowledgeGraph graph={graph} runs={runs} />
      )}
    </div>
  );
}
import { REL_LABEL } from "../lib/relations";

const DEFAULT_OPEN = new Set(["concepto", "modulo", "requisito", "fuente"]);

function Chip({ children, onClick, title }) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      className="rounded-full border border-border bg-panel-2 px-2 py-0.5 text-[11px] text-muted-foreground transition-colors hover:border-accent hover:text-foreground"
    >
      {children}
    </button>
  );
}

function Term({ term, focused, onJump }) {
  const [md, setMd] = useState(null);
  const showTitle = term.titulo && term.titulo !== term.definicion && term.titulo !== term.codigo;
  const toggleMd = async () => {
    if (md) return setMd(null);
    const page = await getKnowledgePage(term.id);
    setMd(page.markdown ?? page.error);
  };
  return (
    <article
      id={`term-${term.id}`}
      className={`border-t border-border py-3 first:border-t-0 ${focused ? "rounded-md bg-accent/10 px-2" : ""}`}
    >
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="font-mono text-[12px] font-semibold text-accent">{term.codigo}</span>
        {showTitle && <h3 className="text-[14px] font-semibold text-foreground">{term.titulo}</h3>}
        {term.estado === "legado" && <Badge title="Corrida anterior a los IDs: sin relaciones entre fases">sin IDs</Badge>}
        {term.estado === "extraido-llm" && <Badge variant="warn">extraído con LLM</Badge>}
        {term.gaps.map((g) => (
          <Badge key={g} variant="err">{g}</Badge>
        ))}
      </div>
      <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{term.definicion}</p>
      {(term.salientes.length > 0 || term.entrantes.length > 0) && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {term.salientes.map((c, i) => (
            <Chip key={`o${i}`} onClick={() => onJump(c.id)} title={`${term.codigo} ${REL_LABEL[c.rel] || c.rel} ${c.codigo}`}>
              {REL_LABEL[c.rel] || c.rel} → {c.codigo}
            </Chip>
          ))}
          {term.entrantes
            // "relacionado con" es simétrico: si ya hay chip saliente al mismo término, no se repite
            .filter((c) => !(c.rel === "relacionado" && term.salientes.some((o) => o.id === c.id && o.rel === "relacionado")))
            .map((c, i) => (
            <Chip key={`i${i}`} onClick={() => onJump(c.id)} title={`${c.codigo} ${REL_LABEL[c.rel] || c.rel} ${term.codigo}`}>
              ← {c.codigo} ({REL_LABEL[c.rel] || c.rel})
            </Chip>
          ))}
        </div>
      )}
      <button type="button" onClick={toggleMd} className="mt-2 text-[11px] text-muted-foreground underline-offset-2 hover:underline">
        {md ? "ocultar .md" : "ver página .md"}
      </button>
      {md && (
        <CodeBlock
          code={md}
          language="markdown"
          accent="#002a8d"
          mode="light"
          className="mt-1.5 max-h-[260px]"
          style={{ "--cb-border": "var(--color-border)" }}
        />
      )}
    </article>
  );
}

function Dictionary({ data }) {
  const [query, setQuery] = useState("");
  const [run, setRun] = useState("");
  const [open, setOpen] = useState(DEFAULT_OPEN);
  const [focusId, setFocusId] = useState(null);

  const q = query.trim().toLowerCase();
  const filtered = useMemo(
    () =>
      data.sections
        .map((s) => ({
          ...s,
          terminos: s.terminos.filter((t) => {
            if (run && t.run !== run && !["concepto", "modulo"].includes(s.tipo)) return false;
            if (!q) return true;
            return `${t.codigo} ${t.titulo} ${t.definicion}`.toLowerCase().includes(q);
          }),
        }))
        .filter((s) => s.terminos.length),
    [data, q, run]
  );

  const jump = (id) => {
    // si el destino está filtrado, se limpian los filtros para poder mostrarlo
    setQuery("");
    setRun("");
    setFocusId(id);
    const section = data.sections.find((s) => s.terminos.some((t) => t.id === id));
    if (section) setOpen((prev) => new Set(prev).add(section.tipo));
  };

  useEffect(() => {
    if (!focusId) return;
    const el = document.getElementById(`term-${focusId}`);
    if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focusId, open]);

  const isOpen = (tipo) => open.has(tipo) || q !== "" || run !== "";
  const toggle = (tipo) =>
    setOpen((prev) => {
      const next = new Set(prev);
      next.has(tipo) ? next.delete(tipo) : next.add(tipo);
      return next;
    });

  return (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <Input className="max-w-[320px]" placeholder="Buscar término, código o definición…" value={query} onChange={(e) => setQuery(e.target.value)} />
        <select
          value={run}
          onChange={(e) => setRun(e.target.value)}
          className="h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground"
        >
          <option value="">Todas las corridas</option>
          {data.runs.map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>
        <span className="ml-auto flex items-center gap-1 text-[12px] text-muted-foreground">
          <AnimatedCounter value={data.totals.nodes} /> términos ·{" "}
          <AnimatedCounter value={data.totals.edges} /> relaciones ·{" "}
          <span className={`flex items-center gap-1 ${data.totals.gaps ? "text-err" : ""}`}>
            <AnimatedCounter value={data.totals.gaps} /> huecos de cobertura
          </span>
        </span>
      </div>

      {filtered.length === 0 && <Card className="text-sm text-muted-foreground">Sin resultados.</Card>}
      {filtered.map((s) => (
        <Card key={s.tipo} className="!p-0">
          <button
            type="button"
            onClick={() => toggle(s.tipo)}
            className="flex w-full items-baseline justify-between px-[18px] py-3 text-left"
          >
            <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{s.titulo}</span>
            <span className="text-[11px] text-muted-foreground">{s.terminos.length} {isOpen(s.tipo) ? "▾" : "▸"}</span>
          </button>
          {isOpen(s.tipo) && (
            <div className="px-[18px] pb-2">
              {s.terminos.map((t) => (
                <Term key={t.id} term={t} focused={t.id === focusId} onJump={jump} />
              ))}
            </div>
          )}
        </Card>
      ))}
    </div>
  );
}

export default function KnowledgeView({ projectId: activeProjectId = "" }) {
  const [dict, setDict] = useState(null);
  const [graph, setGraph] = useState(null);
  const [error, setError] = useState(null);
  const [projects, setProjects] = useState([]);
  // Arranca en el workspace activo del menú; se puede pasar al vault global.
  const [projectId, setProjectId] = useState(activeProjectId);
  useEffect(() => setProjectId(activeProjectId), [activeProjectId]);

  useEffect(() => {
    getProjects().then((data) => setProjects(data.projects || []));
  }, []);

  useEffect(() => {
    setDict(null);
    setGraph(null);
    Promise.all([getDictionary(projectId || undefined), getKnowledgeGraph(projectId || undefined)])
      .then(([d, g]) => {
        setDict(d);
        setGraph(g);
      })
      .catch((e) => setError(String(e)));
  }, [projectId]);

  const projectFilter = projects.length > 0 && (
    <select
      value={projectId}
      onChange={(e) => setProjectId(e.target.value)}
      className="mb-3 h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground"
      title="Filtrar el vault por workspace"
    >
      <option value="">Vault global (todos los workspaces)</option>
      {projects.map((p) => (
        <option key={p.id} value={p.id}>{p.name}</option>
      ))}
    </select>
  );

  if (error) return <Card className="text-sm text-err">No se pudo cargar el vault: {error}</Card>;
  if (!dict || !graph) return <Loading text="Conectando el grafo de conocimiento…" />;
  if (!dict.totals.nodes)
    return (
      <div className="flex flex-col gap-3">
        {projectFilter}
        <Card className="text-sm text-muted-foreground">
          El vault está vacío. Ejecutá <code className="font-mono">python -m knowledge.ingest --all-runs</code> o corré un requerimiento.
        </Card>
      </div>
    );

  return (
    <div className="flex flex-col gap-3">
      {projectFilter}
      <Tabs defaultValue={hashNodeId() ? "graph" : "trace"}>
        <TabsList>
          <TabsTrigger value="trace">Recorrido</TabsTrigger>
          <TabsTrigger value="graph">Mapa completo</TabsTrigger>
          <TabsTrigger value="dictionary">Diccionario</TabsTrigger>
        </TabsList>
        <TabsContent value="trace">
          <KnowledgeTrace data={dict} />
        </TabsContent>
        <TabsContent value="dictionary">
          <Dictionary data={dict} />
        </TabsContent>
        <TabsContent value="graph">
          <GraphTab graph={graph} runs={dict.runs} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
