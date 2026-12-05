import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { getKnowledgePage } from "../api";
import { Badge } from "./ui/badge";
import { REL_LABEL } from "../lib/relations";
import { COLOR_HEX, TYPE_LABEL } from "../lib/graphStyle";

// Panel lateral con la "página" del nodo seleccionado, al estilo del
// aicodingdictionary: tipo y posición, título grande, definición y conexiones.
export default function NodeDetailPanel({ node, links, byId, index, total, onSelect, onClose, onPrev, onNext }) {
  const [md, setMd] = useState(null);

  useEffect(() => setMd(null), [node?.id]);
  if (!node) return null;

  const sid = (x) => x.id ?? x;
  const out = links.filter((l) => sid(l.source) === node.id).map((l) => ({ rel: l.rel, other: byId[sid(l.target)], out: true }));
  const inc = links.filter((l) => sid(l.target) === node.id).map((l) => ({ rel: l.rel, other: byId[sid(l.source)], out: false }));
  const conns = [...out, ...inc].filter((c) => c.other);

  const toggleMd = async () => {
    if (md) return setMd(null);
    const page = await getKnowledgePage(node.id);
    setMd(page.markdown ?? page.error);
  };
  const showTitle = node.titulo && node.titulo !== node.definicion && node.titulo !== node.codigo;

  return (
    <aside className="absolute inset-y-0 right-0 z-10 flex w-full max-w-[380px] flex-col border-l border-border bg-panel/95 backdrop-blur-sm">
      <div className="flex items-center justify-between px-5 pt-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        <span className="flex items-center gap-2">
          <span className="inline-block size-2.5 rounded-full" style={{ background: COLOR_HEX[node.tipo] }} />
          {TYPE_LABEL[node.tipo] || node.tipo}
        </span>
        <span className="flex items-center gap-3">
          <span><span className="text-foreground">{index + 1}</span> / {total}</span>
          <button type="button" onClick={onClose} aria-label="Cerrar" className="rounded-full border border-border p-1 hover:border-accent hover:text-foreground">
            <X className="size-3.5" />
          </button>
        </span>
      </div>

      <div className="flex-1 overflow-y-auto px-5 pb-4">
        <h3 className="mt-3 break-words text-[26px] font-bold leading-tight text-foreground">{node.codigo}</h3>
        {showTitle && <p className="mt-1 text-[14px] font-semibold text-foreground">{node.titulo}</p>}
        <p className="mt-3 text-[14px] leading-relaxed text-muted-foreground">{node.definicion}</p>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {node.estado === "legado" && <Badge title="Corrida anterior a los IDs: sin relaciones entre fases">sin IDs</Badge>}
          {node.estado === "extraido-llm" && <Badge variant="warn">extraído con LLM</Badge>}
          {node.gaps.map((g) => <Badge key={g} variant="err">{g}</Badge>)}
        </div>

        <h4 className="mt-5 border-t border-border pt-3 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Conectado con ({conns.length})
        </h4>
        {conns.length === 0 && <p className="mt-2 text-[12.5px] text-muted-foreground">Sin conexiones.</p>}
        <ul className="mt-2 flex flex-col gap-1.5">
          {conns.map((c, i) => (
            <li key={i}>
              <button
                type="button"
                onClick={() => onSelect(c.other.id)}
                className="flex w-full items-baseline gap-2 rounded-md border border-border bg-panel-2 px-2.5 py-1.5 text-left text-[12.5px] hover:border-accent"
              >
                <span className="shrink-0 text-[11px] text-muted-foreground">
                  {c.out ? `${REL_LABEL[c.rel] || c.rel} →` : `← ${REL_LABEL[c.rel] || c.rel}`}
                </span>
                <span className="whitespace-nowrap font-mono font-semibold text-accent">{c.other.codigo}</span>
                <span className="truncate text-muted-foreground">{c.other.titulo !== c.other.codigo ? c.other.titulo : ""}</span>
              </button>
            </li>
          ))}
        </ul>

        <button type="button" onClick={toggleMd} className="mt-4 text-[11.5px] text-muted-foreground underline-offset-2 hover:underline">
          {md ? "ocultar página .md" : "ver página .md"}
        </button>
        {md && <pre className="mt-1.5 max-h-[240px] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-background p-2.5 text-[11px]">{md}</pre>}
      </div>

      <div className="grid grid-cols-2 border-t border-border">
        <button type="button" onClick={onPrev} className="flex items-center gap-2 px-4 py-3 text-left text-[12px] text-muted-foreground hover:bg-panel-2 hover:text-foreground">
          <ChevronLeft className="size-4" /> Anterior
        </button>
        <button type="button" onClick={onNext} className="flex items-center justify-end gap-2 border-l border-border px-4 py-3 text-right text-[12px] text-muted-foreground hover:bg-panel-2 hover:text-foreground">
          Siguiente <ChevronRight className="size-4" />
        </button>
      </div>
    </aside>
  );
}
