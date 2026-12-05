import { useEffect, useState } from "react";
import { Brain } from "lucide-react";
import { getCerebroSolutions } from "../api";
import { Badge } from "./ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

const NONE = "__none__";

// Requerimiento desde el Cerebro CIX: una Solución (SOL) del cerebro, leída por
// MCP con su Decisión, requisitos de salida, sistemas y guías (cerebro_mcp.py).
// Sin la integración activa (ruedita > Integraciones) no se muestra.
export default function CerebroPicker({ projectId, value, onChange }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    let alive = true;
    setData(null);
    getCerebroSolutions(projectId)
      .then((d) => alive && setData(d))
      .catch(() => alive && setData({ enabled: false }));
    return () => {
      alive = false;
    };
  }, [projectId]);

  if (!data?.enabled) return null;
  const solutions = data.solutions || [];
  const selected = solutions.find((s) => s.id === value);

  return (
    <div className="grid gap-1.5 rounded-md border border-border bg-panel-2 p-2.5">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-foreground">
        <Brain className="size-3.5 text-accent" />
        <span className="font-semibold">Desde el Cerebro CIX</span>
        <span className="text-[11px] text-muted-foreground">perfil {data.perfil || "transversal"}</span>
      </div>
      {data.error ? (
        <span className="text-[11.5px] text-err">{data.error}</span>
      ) : (
        <Select
          value={value || NONE}
          onValueChange={(v) => onChange(v === NONE ? null : solutions.find((s) => s.id === v))}
        >
          <SelectTrigger>
            <SelectValue placeholder="Elegí una Solución" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={NONE}>Sin Solución: solo el texto de abajo</SelectItem>
            {solutions.map((s) => (
              <SelectItem key={s.id} value={s.id}>
                {s.id} · {s.nombre}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {!data.error && solutions.length === 0 && (
        <span className="text-[11px] text-muted-foreground">Este perfil no ve ninguna Solución en el cerebro.</span>
      )}
      {selected && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
          <Badge variant={selected.certificacion === "certificado" ? "ok" : "warn"}>{selected.certificacion}</Badge>
          <Badge variant={selected.confianza === "alta" ? "ok" : selected.confianza === "baja" ? "err" : "warn"}>
            confianza {selected.confianza}
          </Badge>
          {selected.vencida && <Badge variant="err">vencida</Badge>}
          <span>
            Specify, Plan, Review y Deploy reciben la Solución, su Decisión, requisitos de salida y sistemas. Lo no
            certificado se trata como supuesto a validar.
          </span>
        </div>
      )}
    </div>
  );
}
