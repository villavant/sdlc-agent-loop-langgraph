import { useMemo, useRef, useState } from "react";
import { Layers } from "lucide-react";
import { Card, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { CodeBlock } from "./ui/code-block";
import { phaseSdd } from "../state/runReducer";

// Un color por tipo de pieza, en el mismo orden en que se apilan (paleta
// categórica clara validada con el skill de dataviz sobre el blanco del panel;
// los tres tonos de menos contraste van siempre con leyenda y en la lista).
// El system prompt es un costo fijo del rol: va en gris, fuera de la paleta.
const KINDS = {
  system: { label: "System prompt del rol", color: "#b3bccb" },
  retry_note: { label: "Nota de reintento", color: "#2a78d6" },
  constitution: { label: "Constitution", color: "#eb6834" },
  requirement: { label: "Requerimiento", color: "#1baf7a" },
  // magenta de la marca CIX: lo que viene del Cerebro CIX por MCP
  brain: { label: "Cerebro CIX", color: "#d3017f" },
  inventory: { label: "Inventario de artefactos", color: "#eda100" },
  workspace: { label: "Corridas previas del workspace", color: "#e87ba4" },
  codebase: { label: "Código actual del producto", color: "#8a5a2b" },
  skill: { label: "Skills del stack", color: "#0f8a8a" },
  team_note: { label: "Equipo reducido", color: "#a35c00" },
  artifact: { label: "Artefactos previos", color: "#008300" },
  test_report: { label: "Resultado de tests", color: "#4a3aa7" },
  qa_feedback: { label: "Feedback de QA", color: "#e34948" },
  // Los 8 colores categóricos ya están usados: la indicación humana va en un
  // neutro oscuro (el gris claro es el system prompt), con su propia etiqueta.
  human_guidance: { label: "Indicación humana", color: "#202e44" },
};
const KIND_ORDER = Object.keys(KINDS);
// Textura para las piezas resumidas (CONTEXT_MODE=graph): mismo color, rayado a 45°.
const DIGEST_TEXTURE = "repeating-linear-gradient(45deg, rgba(255,255,255,0.6) 0 3px, transparent 3px 7px)";
const SDD_BY_PHASE = new Proxy({}, { get: (_, id) => phaseSdd(id) });
const fmt = (n) => (n == null ? "—" : n.toLocaleString("es-PE"));

function segmentsOf(window) {
  const sp = window.system_prompt || { chars: 0, tokens_est: 0 };
  return [
    { kind: "system", label: "System prompt del rol", mode: "full", chars: sp.chars, tokens_est: sp.tokens_est, text: null },
    ...(window.parts || []),
  ];
}

// Tokens reales: el `usage` de cada llamada llega en el mismo orden que su
// `context_window`, así que se emparejan por posición dentro de la fase.
function withRealTokens(windows, usage) {
  const usageByPhase = {};
  for (const u of usage) (usageByPhase[u.phase] ||= []).push(u);
  const seen = {};
  return windows.map((w) => {
    const i = (seen[w.phase] = (seen[w.phase] ?? -1) + 1);
    const segments = segmentsOf(w);
    return {
      ...w,
      segments,
      total: segments.reduce((acc, s) => acc + (s.tokens_est || 0), 0),
      real: usageByPhase[w.phase]?.[i]?.input_tokens ?? null,
    };
  });
}

function rowLabel(w, attemptsByPhase) {
  const base = SDD_BY_PHASE[w.phase] || w.phase;
  return attemptsByPhase[w.phase] > 1 ? `${base} · intento ${w.attempt}` : base;
}

function Legend({ kinds, hasDigest }) {
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
      {kinds.map((k) => (
        <span key={k} className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-[3px]" style={{ background: KINDS[k].color }} />
          {KINDS[k].label}
        </span>
      ))}
      {hasDigest && (
        <span className="flex items-center gap-1.5">
          <span
            className="inline-block size-2.5 rounded-[3px]"
            style={{ background: "#5b687c", backgroundImage: DIGEST_TEXTURE }}
          />
          resumido por IDs (modo graph)
        </span>
      )}
    </div>
  );
}

function StackedRow({ w, label, scaleMax, budget, selected, onSelect, onHover }) {
  const overBudget = w.total > budget;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`grid w-full grid-cols-[152px_1fr_88px] items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-panel-2 ${
        selected ? "bg-panel-2 ring-1 ring-border" : ""
      }`}
    >
      <span className="truncate text-[12px] text-foreground">{label}</span>
      <span className="relative h-4">
        <span
          className="absolute inset-y-0 left-0 flex gap-[2px] overflow-hidden rounded-[4px]"
          style={{ width: `${(w.total / scaleMax) * 100}%` }}
        >
          {w.segments.map((s, i) =>
            s.tokens_est > 0 ? (
              <span
                key={i}
                className="h-full min-w-[2px]"
                style={{
                  flexGrow: s.tokens_est,
                  flexBasis: 0,
                  background: KINDS[s.kind]?.color || "#5b687c",
                  backgroundImage: s.mode === "digest" ? DIGEST_TEXTURE : undefined,
                }}
                onMouseEnter={(e) => onHover(e, w, s)}
                onMouseMove={(e) => onHover(e, w, s)}
                onMouseLeave={() => onHover(null)}
              />
            ) : null
          )}
        </span>
        {/* presupuesto de tokens (CONTEXT_TOKEN_BUDGET) */}
        <span
          className="pointer-events-none absolute -inset-y-1 w-0 border-l border-dashed border-muted-foreground"
          style={{ left: `${(budget / scaleMax) * 100}%` }}
        />
      </span>
      <span className="text-right text-[11px] tabular-nums text-muted-foreground">
        ≈{fmt(w.total)}
        {overBudget && <span className="ml-1 text-err">▲</span>}
      </span>
    </button>
  );
}

function Detail({ w, label }) {
  return (
    <div className="mt-3 rounded-md border border-border">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-[12px]">
        <span className="font-semibold text-foreground">
          {label} — {w.role_name}
        </span>
        <Badge>modo {w.context_mode}</Badge>
        <span className="text-muted-foreground">
          ≈{fmt(w.total)} tokens estimados
          {w.real != null && (
            <>
              {" "}· <span className="text-foreground">{fmt(w.real)} reales</span> según el proveedor
            </>
          )}
          {" "}· presupuesto {fmt(w.budget)}
        </span>
      </div>
      <ul>
        {w.segments.map((s, i) => {
          const pct = w.total ? Math.round((s.tokens_est / w.total) * 100) : 0;
          const head = (
            <span className="grid grid-cols-[14px_1fr_auto_auto] items-center gap-2 text-[12px]">
              <span className="inline-block size-2.5 rounded-[3px]" style={{ background: KINDS[s.kind]?.color, backgroundImage: s.mode === "digest" ? DIGEST_TEXTURE : undefined }} />
              <span className="truncate text-foreground">
                {s.label}
                {s.mode === "digest" && <span className="ml-1.5 text-[10.5px] text-muted-foreground">(resumen)</span>}
                {s.truncated && <span className="ml-1.5 text-[10.5px] text-warn">(texto recortado en el visor)</span>}
              </span>
              <span className="tabular-nums text-muted-foreground">≈{fmt(s.tokens_est)} tok</span>
              <span className="w-10 text-right tabular-nums text-muted-foreground">{pct}%</span>
            </span>
          );
          return (
            <li key={i} className="border-t border-border first:border-t-0">
              {s.text == null ? (
                <div className="px-3 py-1.5" title="Fijo por rol: definido en roles.py">
                  {head}
                </div>
              ) : (
                <details>
                  <summary className="cursor-pointer list-none px-3 py-1.5 hover:bg-panel-2">{head}</summary>
                  <CodeBlock
                    code={s.text}
                    filename={s.label}
                    language="markdown"
                    accent="#002a8d"
                    mode="light"
                    className="max-h-[260px] rounded-none border-0 border-t"
                    style={{ "--cb-border": "var(--color-border)" }}
                  />
                </details>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// Corridas grabadas antes de que existiera el evento `context_window`: solo
// hay caracteres del contexto por llamada (evento `usage`).
function LegacyRows({ usage }) {
  const rows = usage.map((u) => ({ phase: u.phase, tokens: Math.ceil((u.context_chars || 0) / 4), real: u.input_tokens }));
  const max = Math.max(1, ...rows.map((r) => r.tokens));
  return (
    <>
      <div className="mb-2 text-[11.5px] text-muted-foreground">
        Corrida anterior al visor: solo se conoce el tamaño total de cada llamada, no su desglose.
      </div>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-[152px_1fr_88px] items-center gap-2 px-1.5 py-1">
          <span className="text-[12px] text-foreground">{SDD_BY_PHASE[r.phase] || r.phase}</span>
          <span className="h-4">
            <span className="block h-full rounded-[4px] bg-muted-foreground/60" style={{ width: `${(r.tokens / max) * 100}%` }} />
          </span>
          <span className="text-right text-[11px] tabular-nums text-muted-foreground">≈{fmt(r.tokens)}</span>
        </div>
      ))}
    </>
  );
}

export default function ContextWindowViewer({ contextWindows = [], usage = [] }) {
  const [selected, setSelected] = useState(null);
  const [tip, setTip] = useState(null);
  const boxRef = useRef(null);

  const windows = useMemo(() => withRealTokens(contextWindows, usage), [contextWindows, usage]);
  if (!windows.length && !usage.length) return null;

  const attemptsByPhase = windows.reduce((acc, w) => ({ ...acc, [w.phase]: Math.max(acc[w.phase] || 0, w.attempt) }), {});
  const budget = windows[0]?.budget || 8000;
  const scaleMax = Math.max(budget * 1.1, ...windows.map((w) => w.total));
  const kindsPresent = KIND_ORDER.filter((k) => windows.some((w) => w.segments.some((s) => s.kind === k && s.tokens_est > 0)));
  const hasDigest = windows.some((w) => w.segments.some((s) => s.mode === "digest"));
  const selIndex = selected ?? windows.length - 1;
  const current = windows[selIndex];
  const overCount = windows.filter((w) => w.total > budget).length;

  function onHover(e, w, s) {
    if (!e) return setTip(null);
    const box = boxRef.current.getBoundingClientRect();
    const pct = w.total ? Math.round((s.tokens_est / w.total) * 100) : 0;
    setTip({ x: e.clientX - box.left, y: e.clientY - box.top, s, pct });
  }

  return (
    <Card>
      <CardTitle className="flex items-center gap-1.5">
        <Layers className="size-3.5 text-accent" /> Ventana de contexto
      </CardTitle>
      {!windows.length ? (
        <LegacyRows usage={usage} />
      ) : (
        <>
          <div className="mb-2 text-[11.5px] text-muted-foreground">
            Qué recibió el modelo en cada llamada, pieza por pieza (≈4 caracteres por token). La línea punteada es el
            presupuesto de {fmt(budget)} tokens
            {overCount > 0 && <span className="text-err"> — {overCount} llamada(s) lo superan ▲</span>}. Clic en una
            fila para ver el texto exacto.
          </div>
          <div ref={boxRef} className="relative" onMouseLeave={() => setTip(null)}>
            {windows.map((w, i) => (
              <StackedRow
                key={i}
                w={w}
                label={rowLabel(w, attemptsByPhase)}
                scaleMax={scaleMax}
                budget={budget}
                selected={i === selIndex}
                onSelect={() => setSelected(i)}
                onHover={onHover}
              />
            ))}
            {tip && (
              <div
                className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-md border border-border bg-background px-2 py-1 text-[11px] shadow-lg"
                style={{ left: tip.x, top: tip.y - 8 }}
              >
                <div className="text-foreground">{tip.s.label}</div>
                <div className="tabular-nums text-muted-foreground">
                  ≈{fmt(tip.s.tokens_est)} tokens · {tip.pct}%{tip.s.mode === "digest" ? " · resumen" : ""}
                </div>
              </div>
            )}
          </div>
          <div className="mt-2.5">
            <Legend kinds={kindsPresent} hasDigest={hasDigest} />
          </div>
          {current && <Detail w={current} label={rowLabel(current, attemptsByPhase)} />}
        </>
      )}
    </Card>
  );
}
