import { useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import { continueRun, getRunResume } from "../api";
import { phaseName } from "../state/runReducer";
import { Button } from "./ui/button";

// Una corrida que falló no es el final: se puede seguir desde la fase que no
// terminó, con lo que ya entregaron las anteriores y más intentos de validación.
export default function ContinueRunPanel({ runId, onContinued }) {
  const [info, setInfo] = useState(null);
  const [extra, setExtra] = useState(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    setInfo(null);
    setError(null);
    getRunResume(runId)
      .then((d) => {
        setInfo(d);
        setExtra(d.default_extra_attempts);
      })
      .catch(() => setInfo({ resumable: false, reason: "no se pudo consultar si la corrida se puede continuar" }));
  }, [runId]);

  if (!info) return null;
  if (!info.resumable) {
    return <div className="mt-3 text-[11.5px] text-muted-foreground">No se puede continuar: {info.reason}.</div>;
  }

  async function send() {
    setSending(true);
    setError(null);
    const { ok, data } = await continueRun(runId, extra);
    if (!ok) {
      setError(data.error || "no se pudo continuar la corrida");
      setSending(false);
      return;
    }
    onContinued(data.project_id);
  }

  const phase = phaseName(info.phase);
  return (
    <div className="mt-3 rounded-md border border-warn bg-warn/10 p-3 text-[12.5px]">
      <div className="font-semibold text-warn">La corrida se quedó en {phase}</div>
      <div className="text-muted-foreground">
        ¿Querés continuar desde ahí con más intentos? Se reutilizan los {info.artifact_count} artefacto(s) que las fases
        anteriores ya entregaron; no se repite lo hecho. Se crea una corrida nueva y esta queda en el historial.
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-2.5">
        <label className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
          Intentos adicionales por fase
          <select
            value={extra ?? ""}
            onChange={(e) => setExtra(Number(e.target.value))}
            className="h-8 rounded-md border border-border bg-panel-2 px-2 text-[12px] text-foreground"
            disabled={sending}
          >
            {Array.from({ length: info.max_extra_attempts }, (_, i) => i + 1).map((n) => (
              <option key={n} value={n}>
                +{n}
              </option>
            ))}
          </select>
        </label>
        <Button variant="cta" size="sm" onClick={send} disabled={sending}>
          <RotateCw className="size-3.5" /> {sending ? "Continuando…" : `Continuar desde ${phase}`}
        </Button>
      </div>
      {error && <div className="mt-2 text-[12px] text-err">{error}</div>}
    </div>
  );
}
