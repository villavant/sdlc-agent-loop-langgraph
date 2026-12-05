import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowDown, ChevronDown, ChevronUp, FileCode2 } from "lucide-react";
import { phaseAvatar, phaseColor, phaseName, phaseSdd } from "../state/runReducer";
import { cn } from "../lib/utils";
import { PhaseOrb } from "../lib/orbs";
import { CodeBlock } from "./ui/code-block";

// Líneas visibles de una burbuja: la cola mientras el agente escribe, la
// cabeza cuando ya terminó. El resto queda a un clic ("Ver completo").
const STREAM_TAIL_LINES = 12;
const COLLAPSED_LINES = 5;
// Distancia al fondo (px) bajo la cual se considera que el usuario "sigue" el chat.
const STICK_THRESHOLD = 80;

function Avatar({ phase }) {
  return (
    <div
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border bg-panel-2 text-[13px]"
      style={{
        borderColor: phaseColor(phase),
        color: phaseColor(phase),
        background: `color-mix(in srgb, ${phaseColor(phase)} 20%, transparent)`,
      }}
      aria-hidden="true"
    >
      {phaseAvatar(phase)}
    </div>
  );
}

// Separa el texto del agente en tramos de prosa y bloques ``` de código.
function splitFences(text) {
  const parts = [];
  const re = /```([\w.+-]*)[^\n]*\n([\s\S]*?)(?:```|$)/g;
  let last = 0;
  let m;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push({ type: "text", text: text.slice(last, m.index) });
    parts.push({ type: "code", lang: m[1] || "text", text: m[2] });
    last = re.lastIndex;
  }
  if (last < text.length) parts.push({ type: "text", text: text.slice(last) });
  return parts.filter((p) => p.text.trim());
}

function BubbleBody({ entry, expanded }) {
  const lines = entry.text.split("\n");
  if (expanded) {
    return (
      <div className="flex flex-col gap-2">
        {splitFences(entry.text).map((p, i) =>
          p.type === "code" ? (
            <CodeBlock
              key={i}
              code={p.text}
              language={p.lang}
              accent="#002a8d"
              mode="light"
              className="max-h-[320px]"
              style={{ "--cb-border": "var(--color-border)" }}
            />
          ) : (
            <div key={i} className="whitespace-pre-wrap break-words">
              {p.text.trim()}
            </div>
          )
        )}
      </div>
    );
  }
  if (entry.streaming) {
    // Alto fijo mientras escribe (6 renglones), con el texto anclado abajo y lo
    // que no entra recortado arriba. Si la caja creciera y se achicara con cada
    // token (los renglones del final cambian de largo), todo el chat temblaría.
    return (
      <div className="flex h-[8.7em] flex-col justify-end overflow-hidden [mask-image:linear-gradient(to_top,black_60%,transparent)]">
        <div className="whitespace-pre-wrap break-words">{lines.slice(-STREAM_TAIL_LINES).join("\n")}</div>
      </div>
    );
  }
  const shown = lines.slice(0, COLLAPSED_LINES);
  const hidden = lines.length > shown.length;
  return (
    <div className="relative">
      <div
        className={cn(
          "whitespace-pre-wrap break-words",
          hidden && "[mask-image:linear-gradient(to_bottom,black_55%,transparent)]"
        )}
      >
        {shown.join("\n")}
      </div>
    </div>
  );
}

function Bubble({ entry, onShowArtifacts }) {
  const [expanded, setExpanded] = useState(false);
  const lineCount = entry.text.split("\n").length;
  const canExpand = !entry.streaming && lineCount > COLLAPSED_LINES;
  const color = phaseColor(entry.phase);
  return (
    <div className="chat-entry-in flex items-start gap-2">
      <Avatar phase={entry.phase} />
      <div
        className="min-w-0 flex-1 rounded-[10px] border border-border border-l-[3px] bg-panel-2 px-3 py-2.5 text-[12.5px] leading-[1.45]"
        style={{ borderLeftColor: color }}
      >
        <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px]">
          <span className="font-bold" style={{ color }}>
            {phaseName(entry.phase)}
          </span>
          <span className="text-muted-foreground">{phaseSdd(entry.phase)}</span>
          {entry.attempt > 1 && (
            <span className="rounded-full border border-warn px-1.5 text-[10px] text-warn">intento {entry.attempt}</span>
          )}
          {entry.streaming && (
            <span className="ml-auto flex items-center gap-1 text-muted-foreground">
              <PhaseOrb phase={entry.phase} size={20} /> escribiendo…
            </span>
          )}
        </div>
        <BubbleBody entry={entry} expanded={expanded} />
        {(canExpand || entry.artifactCount > 0) && (
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]">
            {canExpand && (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className="flex items-center gap-1 font-medium text-accent hover:underline"
              >
                {expanded ? <ChevronUp className="size-3" /> : <ChevronDown className="size-3" />}
                {expanded ? "Colapsar" : `Ver completo (${lineCount} líneas)`}
              </button>
            )}
            {entry.artifactCount > 0 && (
              <button
                type="button"
                onClick={onShowArtifacts}
                className="flex items-center gap-1 rounded-full border border-border bg-panel px-2 py-0.5 text-muted-foreground hover:border-accent hover:text-accent"
              >
                <FileCode2 className="size-3" />
                {entry.artifactCount} archivo{entry.artifactCount === 1 ? "" : "s"} → Artefactos
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function PhaseDivider({ entry }) {
  const color = phaseColor(entry.phase);
  return (
    <div className="chat-entry-in flex items-center gap-2 pt-1 text-[11px] font-semibold" style={{ color }}>
      <span className="h-px flex-1" style={{ background: `color-mix(in srgb, ${color} 35%, transparent)` }} />
      <span>
        {phaseAvatar(entry.phase)} {entry.text}
      </span>
      <span className="h-px flex-1" style={{ background: `color-mix(in srgb, ${color} 35%, transparent)` }} />
    </div>
  );
}

function SystemChip({ entry }) {
  return (
    <div
      className={cn(
        "chat-entry-in self-start rounded-md px-2 py-1 text-[11px] leading-snug",
        entry.isError ? "bg-err/10 text-err" : "bg-panel-2 text-muted-foreground",
        entry.level === "detail" && "opacity-80"
      )}
    >
      {entry.text}
      {entry.links?.length > 0 && (
        <span className="ml-1 inline-flex flex-wrap gap-x-2.5">
          {entry.links.map((l) => (
            <a
              key={l.url}
              href={l.url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-foreground underline underline-offset-2"
            >
              {l.label}
            </a>
          ))}
        </span>
      )}
    </div>
  );
}

// `showDetails`: si es false, se ocultan los eventos técnicos (nivel "detail")
// y el chat cuenta solo la historia: fases, mensajes de agentes e hitos.
export default function ChatPane({ chat, typingPhase, showDetails = false, onShowArtifacts, className }) {
  const ref = useRef(null);
  const stickRef = useRef(true);
  const [hasNew, setHasNew] = useState(false);

  const visible = showDetails ? chat : chat.filter((e) => e.kind !== "system" || e.level !== "detail");
  // El orb "pensando" solo hace falta hasta que llega el primer token de la fase.
  const typingHasBubble = typingPhase && chat.some((e) => e.kind === "bubble" && e.phase === typingPhase && e.streaming);

  function scrollToBottom() {
    const el = ref.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    stickRef.current = true;
    setHasNew(false);
  }

  function onScroll() {
    const el = ref.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_THRESHOLD;
    stickRef.current = near;
    if (near) setHasNew(false);
  }

  // Autoscroll solo si el usuario ya estaba abajo: si subió a leer, no se le mueve el texto.
  useLayoutEffect(() => {
    if (stickRef.current) scrollToBottom();
    else setHasNew(true);
  }, [chat, typingPhase]);

  // Al cambiar de corrida (chat vacío) se vuelve a seguir el final.
  useEffect(() => {
    if (!chat.length) stickRef.current = true;
  }, [chat.length]);

  return (
    <div className={cn("relative min-h-0", className)}>
      <div ref={ref} onScroll={onScroll} className="flex h-full flex-col gap-2.5 overflow-y-auto pr-1">
        {!visible.length && !typingPhase && (
          <div className="m-auto max-w-[320px] py-10 text-center text-[12px] text-muted-foreground">
            Cuando inicies una corrida, aquí verás a cada agente trabajar, fase por fase.
          </div>
        )}
        {visible.map((entry) =>
          entry.kind === "bubble" ? (
            <Bubble key={entry.id} entry={entry} onShowArtifacts={onShowArtifacts} />
          ) : entry.level === "phase" ? (
            <PhaseDivider key={entry.id} entry={entry} />
          ) : (
            <SystemChip key={entry.id} entry={entry} />
          )
        )}

        {typingPhase && !typingHasBubble && (
          <div key={`typing-${typingPhase}`} className="chat-entry-in flex items-start gap-2">
            <Avatar phase={typingPhase} />
            <div
              className="flex flex-col gap-1 rounded-[10px] border border-border border-l-[3px] bg-panel-2 px-3 py-2.5"
              style={{ borderLeftColor: phaseColor(typingPhase) }}
            >
              <span className="text-[11px] font-bold" style={{ color: phaseColor(typingPhase) }}>
                {phaseName(typingPhase)}
              </span>
              <div className="flex items-center gap-2 py-[1px] text-[11.5px] text-muted-foreground">
                <PhaseOrb phase={typingPhase} size={32} />
                pensando…
              </div>
            </div>
          </div>
        )}
      </div>
      {hasNew && (
        <button
          type="button"
          onClick={scrollToBottom}
          className="absolute bottom-2 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-full bg-accent px-3 py-1 text-[11px] font-medium text-accent-foreground shadow-md"
        >
          <ArrowDown className="size-3" /> Nuevos mensajes
        </button>
      )}
    </div>
  );
}
