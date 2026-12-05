import { useEffect, useState } from "react";
import { MonitorPlay, ExternalLink, RotateCw, Maximize2, Minimize2, FlaskConical } from "lucide-react";
import { getRunPreview, runPreviewTests, previewPageUrl } from "../api";
import { Card, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { cn } from "../lib/utils";

const KIND_LABEL = { react: "App React", html: "Página HTML", python: "Python", none: "Sin código" };

// "Qué se implementó", visto funcionando: la app web en un iframe aislado
// (ver preview.py) o, si es Python, sus tests corridos en el sandbox.
export default function PreviewPanel({ runId, running }) {
  const [info, setInfo] = useState(null);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [tests, setTests] = useState(null); // { pending } | resultado de run_pytest | { error }

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    setError(null);
    getRunPreview(runId)
      .then((d) => !cancelled && (d.error ? setError(d.error) : setInfo(d)))
      .catch(() => !cancelled && setError("no se pudo leer la vista previa"));
    return () => {
      cancelled = true;
    };
    // al terminar la corrida vuelve a detectar (ya están todos los archivos)
  }, [runId, running, reloadKey]);

  async function handleRunTests() {
    setTests({ pending: true });
    const { ok, data } = await runPreviewTests(runId);
    setTests(ok ? data : { error: data.error || "no se pudieron correr los tests" });
  }

  if (!runId) return null;
  const web = info && (info.kind === "react" || info.kind === "html");
  const src = `${previewPageUrl(runId)}?v=${reloadKey}`;

  return (
    <Card className={cn(expanded && "fixed inset-4 z-50 flex flex-col shadow-2xl")}>
      <CardTitle className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5">
          <MonitorPlay className="size-3.5 text-accent" /> Vista previa
          {info && <Badge variant={info.kind === "none" ? "default" : "ok"}>{KIND_LABEL[info.kind]}</Badge>}
        </span>
        <span className="flex items-center gap-1">
          <Button variant="ghost" size="sm" title="Recargar" onClick={() => setReloadKey((k) => k + 1)}>
            <RotateCw className="size-3.5" />
          </Button>
          {web && (
            <>
              <Button variant="ghost" size="sm" title={expanded ? "Achicar" : "Agrandar"} onClick={() => setExpanded((v) => !v)}>
                {expanded ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
              </Button>
              <Button asChild variant="ghost" size="sm">
                <a href={src} target="_blank" rel="noreferrer" title="Abrir en otra pestaña">
                  <ExternalLink className="size-3.5" />
                </a>
              </Button>
            </>
          )}
        </span>
      </CardTitle>

      {error && <div className="text-[12px] text-err">{error}</div>}
      {running && (
        <div className="mb-2 text-[11.5px] text-muted-foreground">
          La corrida sigue en curso: lo que ves es lo generado hasta ahora.
        </div>
      )}

      {info?.notes?.length > 0 && (
        <div className="mb-2 text-[11.5px] text-muted-foreground">{info.notes.join(" ")}</div>
      )}

      {web && (
        <>
          <div className="mb-1.5 text-[11px] text-muted-foreground">
            Entrada: <code>{info.entry}</code> · se transpila en el navegador (React y paquetes desde esm.sh), sin
            npm. Corre aislada: no tiene acceso al dashboard.
          </div>
          <iframe
            key={reloadKey}
            title="Vista previa de la app generada"
            src={src}
            sandbox="allow-scripts allow-forms allow-modals allow-popups"
            className={cn(
              "w-full rounded-md border border-border bg-white",
              expanded ? "min-h-0 flex-1" : "h-[520px]"
            )}
          />
        </>
      )}

      {info && info.tests.length > 0 && (
        <div className="mt-3 flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            <FlaskConical className="size-3.5 text-accent" />
            <span>
              Tests: <code>{info.tests.join(", ")}</code>
            </span>
          </div>
          {info.tests.some((t) => t.endsWith(".py")) &&
            (info.can_run_tests ? (
              <Button variant="secondary" onClick={handleRunTests} disabled={tests?.pending}>
                {tests?.pending ? "Corriendo tests…" : "Correr tests en el sandbox"}
              </Button>
            ) : (
              <span className="text-[11.5px] text-muted-foreground">
                El sandbox de tests está apagado en esta instancia.
              </span>
            ))}
          {tests && !tests.pending && (
            <div className="flex flex-col gap-1">
              {tests.error ? (
                <span className="text-[12px] text-err">{tests.error}</span>
              ) : (
                <Badge variant={tests.passed ? "ok" : "err"} className="self-start">
                  {!tests.ran ? "sin tests que correr" : tests.passed ? "tests pasaron" : tests.timed_out ? "timeout" : "tests fallaron"}
                </Badge>
              )}
              {tests.output && (
                <pre className="max-h-[260px] overflow-auto rounded-md border border-border bg-panel-2 p-2 text-[11px] leading-snug">
                  {tests.output}
                </pre>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
