import { useEffect, useState } from "react";
import { intervene } from "../api";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";
import { Orb } from "../lib/orbs";

// Largos mínimos: los mismos que valida la API (app/routers/runs.py::MIN_TEXT).
const MIN = { retry: 10, override: 20 };

function useCountdown(since, seconds) {
  const deadline = since ? new Date(since).getTime() + seconds * 1000 : null;
  const [left, setLeft] = useState(() => (deadline ? Math.max(0, deadline - Date.now()) : null));
  useEffect(() => {
    if (!deadline) return undefined;
    const id = setInterval(() => setLeft(Math.max(0, deadline - Date.now())), 1000);
    return () => clearInterval(id);
  }, [deadline]);
  if (left == null) return null;
  const s = Math.round(left / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// Humano en el loop: el Review gate bloqueó sin converger y la corrida está en
// pausa. La persona reintenta con una indicación, acepta el riesgo o corta.
export default function InterventionPanel({ intervention }) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [confirmOverride, setConfirmOverride] = useState(false);
  const [error, setError] = useState(null);
  const countdown = useCountdown(intervention?.since, intervention?.timeoutSeconds || 0);
  if (!intervention?.pending) return null;

  const len = text.trim().length;
  async function send(action) {
    setSending(true);
    setError(null);
    const { ok, data } = await intervene(intervention.runId, action, text.trim());
    if (!ok) {
      setError(data.error || "no se pudo registrar la decisión");
      setSending(false);
    }
  }

  return (
    <div className="mt-2.5 rounded-md border border-warn bg-warn/10 p-3 text-[12.5px]">
      <div className="flex items-start gap-2.5">
        <Orb state="breathing" size={32} color="#b35c00" label="Esperando decisión humana" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-warn">Humano en el loop — {intervention.reason}</div>
          <div className="text-muted-foreground">
            La corrida está en pausa. Si nadie decide{countdown ? ` en ${countdown}` : ""}, se corta.
          </div>
        </div>
      </div>

      {intervention.findings.length > 0 && (
        <div className="mt-2.5">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Hallazgos de QA que siguen abiertos
          </div>
          <ul className="grid gap-0.5 text-foreground">
            {intervention.findings.map((f, i) => (
              <li key={i} className="truncate" title={f}>• {f}</li>
            ))}
          </ul>
        </div>
      )}
      {intervention.qaReport && (
        <details className="mt-1.5">
          <summary className="cursor-pointer text-[11.5px] text-muted-foreground hover:text-foreground">
            Ver el informe completo de QA
          </summary>
          <pre className="mt-1 max-h-[220px] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-panel-2 p-2 text-[11.5px] text-foreground">
            {intervention.qaReport}
          </pre>
        </details>
      )}

      <label className="mt-3 block text-[11.5px] text-muted-foreground" htmlFor="intervention-text">
        Indicación para el Developer (reintentar) o justificación (aceptar el riesgo)
      </label>
      <Textarea
        id="intervention-text"
        className="mt-1"
        value={text}
        disabled={sending}
        onChange={(e) => {
          setText(e.target.value);
          setConfirmOverride(false);
        }}
        placeholder="Ej.: Reducí el alcance a validar solo movimientos del caballo; el resto queda para otra corrida."
      />

      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          disabled={sending || !intervention.canRetry || len < MIN.retry}
          title={
            !intervention.canRetry
              ? "Ya se usaron los reintentos humanos: solo queda aceptar el riesgo o cortar"
              : `Vuelve a Implement con tu indicación y un ciclo más de Review (mín. ${MIN.retry} caracteres)`
          }
          onClick={() => send("retry")}
        >
          Reintentar con esta indicación
          {intervention.canRetry && intervention.retriesLeft != null && (
            <span className="font-normal opacity-80">({intervention.retriesLeft} disponible{intervention.retriesLeft === 1 ? "" : "s"})</span>
          )}
        </Button>
        {!confirmOverride ? (
          <Button
            size="sm"
            variant="outline"
            className="border-warn text-warn"
            disabled={sending || len < MIN.override}
            title={`Deja pasar el Review gate con los hallazgos abiertos (mín. ${MIN.override} caracteres de justificación)`}
            onClick={() => setConfirmOverride(true)}
          >
            Aceptar el riesgo…
          </Button>
        ) : (
          <Button size="sm" variant="destructive" disabled={sending} onClick={() => send("override")}>
            Confirmar override (queda registrado)
          </Button>
        )}
        <Button size="sm" variant="ghost" disabled={sending} onClick={() => send("abort")}>
          Cortar la corrida
        </Button>
        {error && <span className="text-[11.5px] text-err">{error}</span>}
      </div>
      {confirmOverride && (
        <div className="mt-2 text-[11.5px] text-warn">
          El override pasa el gate de seguridad con los hallazgos abiertos. Queda en QA_SECURITY.md, en el PR de GitHub y
          en Confluence, con tu justificación.
        </div>
      )}
    </div>
  );
}
