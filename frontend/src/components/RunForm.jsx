import { useEffect, useState } from "react";
import { Play, ChevronDown, Check, SlidersHorizontal } from "lucide-react";
import { getConstitutions, getProjects, startRun } from "../api";
import { Card } from "./ui/card";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";
import { cn } from "../lib/utils";
import WorkspaceRepo from "./WorkspaceRepo";
import CerebroPicker from "./CerebroPicker";
import TeamChain from "./TeamChain";
import PipelinePreview from "./PipelinePreview";

// Heurística barata: a qué stack se parece el pedido (solo para avisar, nunca decide).
function guessStack(text) {
  if (/\b(p[aá]gina|pantalla|formulario|dashboard|plataforma|portal|interfaz|frontend|landing|panel|visualiz\w*|app web|aplicaci[oó]n web)\b/i.test(text)) return "frontend-react";
  if (/\b(endpoint|api|rest|microservicio|webhook)\b/i.test(text)) return "api-python";
  return null;
}

const EXAMPLES = [
  "Un endpoint que reciba un CSV de transacciones y devuelva un resumen por categoría",
  "Una página que liste solicitudes de crédito con filtro por estado",
  "Un servicio que valide un número de cuenta y su dígito de control",
];

// Ejecutar responde una sola pregunta: ¿qué construyo? El workspace, su stack y
// su equipo se deciden en la pestaña Workspace; aquí solo se muestran.
// `projectId` vive en App: es el mismo workspace que mira la corrida en vivo.
export default function RunForm({
  status,
  running,
  projectId,
  onProjectChange: setProjectId,
  projectsVersion,
  onConfigure,
  prefill,
  hasRun,
}) {
  const [requirement, setRequirement] = useState("");
  // Solución del Cerebro CIX elegida como requerimiento de origen (o null)
  const [brainSolution, setBrainSolution] = useState(null);
  const [error, setError] = useState(null);
  const [fieldError, setFieldError] = useState(null);
  const [starting, setStarting] = useState(false);
  const [constitutions, setConstitutions] = useState([]);
  const [collapsed, setCollapsed] = useState(false);
  const [showPipeline, setShowPipeline] = useState(false);
  const [projects, setProjects] = useState([]);

  function refreshProjects() {
    getProjects().then((data) => {
      const list = data.projects || [];
      setProjects(list);
      // el workspace recordado pudo ser de otra base (o de otro día): se suelta
      if (projectId && !list.some((p) => p.id === projectId)) setProjectId("");
    });
  }

  useEffect(() => {
    if (projectsVersion) refreshProjects();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectsVersion]);

  useEffect(() => {
    getConstitutions().then((data) => setConstitutions(data.constitutions || []));
    refreshProjects();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Al arrancar una corrida el formulario se pliega a una barra: el chat sube a la vista.
  useEffect(() => {
    if (running) setCollapsed(true);
  }, [running]);

  // "Repetir" desde el Historial: trae el requerimiento y abre el formulario.
  useEffect(() => {
    if (!prefill?.text) return;
    setRequirement(prefill.text);
    setCollapsed(false);
  }, [prefill]);

  // otro workspace puede tener otro perfil del cerebro: la Solución elegida se suelta
  useEffect(() => setBrainSolution(null), [projectId]);

  const selectedProject = projects.find((p) => p.id === projectId);
  const labelOf = (id) => constitutions.find((c) => c.id === id)?.label || id;

  // Stack: el guardado en el workspace; si aún no hay, el sugerido o el primero
  // (el backend lo fija en la primera corrida).
  const ownConstitution = selectedProject?.config?.constitution || "";
  const stackId = selectedProject?.config?.stack || selectedProject?.suggested_stack || constitutions[0]?.id || "default";
  const stackLabel = ownConstitution ? "Constitution propia" : labelOf(stackId);

  // Aviso: con el stack equivocado los agentes no reciben los skills que corresponden.
  const guessedStack = guessStack(requirement);
  const stackMismatch = Boolean(
    selectedProject && !ownConstitution && guessedStack && constitutions.some((c) => c.id === guessedStack) && guessedStack !== stackId
  );

  async function handleStart() {
    setError(null);
    setFieldError(null);
    const req = requirement.trim();
    if (!req) return setFieldError("Describe qué quieres que construya el equipo de agentes.");
    if (!projectId) return setFieldError("Elige el workspace de tu equipo antes de correr.");
    const body = {
      mode: "live",
      speed: 1,
      requirement: req,
      constitution_id: stackId,
      include_deploy: true, // con workspace, el backend decide Deploy por el rol DevOps
      project_id: projectId,
    };
    if (brainSolution) body.brain_ref = brainSolution.id;
    setStarting(true);
    const { ok, data } = await startRun(body);
    setStarting(false);
    if (!ok) setError(data.error || "error desconocido");
  }

  const busy = running || starting;
  const reqText = requirement.trim();
  const ready = Boolean(selectedProject && reqText);

  if (collapsed) {
    return (
      <Card className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 sm:py-3">
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          className="flex items-center gap-1.5 text-[13px] font-semibold text-accent hover:underline"
        >
          <ChevronDown className="size-3.5" />
          {running ? "Corrida en curso" : "Nueva corrida"}
        </button>
        {requirement && (
          <span className="min-w-0 flex-1 truncate text-[13px] text-foreground" title={requirement}>
            “{requirement}”
          </span>
        )}
        <span className={cn("ml-auto text-[12px]", error ? "text-err" : "text-muted-foreground")}>
          {error ? `error: ${error}` : status || "listo"}
        </span>
      </Card>
    );
  }

  const checks = [
    { ok: Boolean(selectedProject), label: "Workspace", value: selectedProject ? selectedProject.name : "Elige o crea uno" },
    { ok: Boolean(reqText), label: "Requerimiento", value: brainSolution ? `${brainSolution.id} del Cerebro CIX` : reqText ? "Listo" : "Escribe qué quieres construir" },
  ];

  return (
    <>
      <Card>
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          {/* Izquierda: la única pregunta de esta pantalla */}
          <section className="flex min-w-0 flex-col gap-2.5">
            <h2 className="m-0 text-[15px] font-semibold text-foreground">¿Qué quieres construir?</h2>
            <CerebroPicker
              projectId={projectId}
              value={brainSolution?.id}
              onChange={(sol) => {
                // el texto propuesto se reemplaza solo si no lo editaron
                const auto = (s) => (s ? `Construir ${s.id} · ${s.nombre}` : "");
                if (!requirement.trim() || requirement === auto(brainSolution)) setRequirement(auto(sol));
                setBrainSolution(sol);
                if (fieldError) setFieldError(null);
              }}
            />
            <Textarea
              id="requirement"
              aria-invalid={Boolean(fieldError)}
              className={cn("min-h-[140px] text-[13px]", fieldError && "border-err")}
              placeholder="Describe el requerimiento: qué entra, qué sale y las reglas clave…"
              value={requirement}
              onChange={(e) => {
                setRequirement(e.target.value);
                if (fieldError) setFieldError(null);
              }}
            />
            {fieldError && <span className="text-[12px] text-err">{fieldError}</span>}
            {!reqText && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[12px] text-muted-foreground">Prueba con:</span>
                {EXAMPLES.map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    onClick={() => setRequirement(ex)}
                    className="rounded-full border border-border bg-panel-2 px-2.5 py-1 text-left text-[12px] text-muted-foreground hover:border-accent hover:text-accent"
                  >
                    {ex}
                  </button>
                ))}
              </div>
            )}
            {stackMismatch && (
              <div className="rounded-md border border-warn px-2.5 py-1.5 text-[12px] text-foreground">
                Tu pedido parece de <strong>{labelOf(guessedStack)}</strong>, pero el workspace usa{" "}
                <strong>{stackLabel}</strong>.{" "}
                <button type="button" onClick={onConfigure} className="text-accent hover:underline">
                  Revisar en Workspace
                </button>
              </div>
            )}
          </section>

          {/* Derecha: con qué corre y el botón */}
          <aside className="flex flex-col gap-3 rounded-lg border border-border bg-panel-2 p-3 lg:sticky lg:top-0">
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {checks.map((c) => (
                <li key={c.label} className="flex items-start gap-2">
                  <span
                    className={cn(
                      "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full",
                      c.ok ? "bg-ok text-white" : "border border-dashed border-muted-foreground"
                    )}
                  >
                    {c.ok && <Check className="size-3" />}
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="text-[11px] text-muted-foreground">{c.label}</span>
                    <span className={cn("truncate text-[13px] font-medium", c.ok ? "text-foreground" : "text-muted-foreground")}>
                      {c.value}
                    </span>
                  </span>
                </li>
              ))}
            </ul>

            {selectedProject ? (
              <div className="flex flex-col gap-1.5 border-t border-border pt-3">
                <div className="flex items-center justify-between gap-2 text-[12px]">
                  <span className="text-muted-foreground">
                    Stack: <strong className="font-semibold text-foreground">{stackLabel}</strong>
                  </span>
                  <button type="button" onClick={onConfigure} className="flex items-center gap-1 text-accent hover:underline">
                    <SlidersHorizontal className="size-3" /> Configurar
                  </button>
                </div>
                <TeamChain project={selectedProject} size="sm" />
                <WorkspaceRepo repo={selectedProject.repo} />
              </div>
            ) : (
              <Button variant="secondary" onClick={onConfigure}>
                <SlidersHorizontal className="size-3.5" /> Elegir workspace
              </Button>
            )}

            <Button variant="cta" className="h-10 w-full text-[13px]" onClick={handleStart} disabled={busy || !ready}>
              <Play className="size-4" /> {running ? "Corriendo…" : starting ? "Iniciando…" : "Iniciar corrida"}
            </Button>
            {(error || (status && status !== "listo")) && (
              <div className="flex items-center justify-between gap-2">
                <span className={cn("text-[12px]", error ? "text-err" : "text-muted-foreground")}>
                  {error ? `error: ${error}` : status}
                </span>
                {status && status !== "listo" && !running && (
                  <Button variant="ghost" size="sm" onClick={() => setCollapsed(true)}>
                    Ver corrida
                  </Button>
                )}
              </div>
            )}
            {!hasRun && (
              <button
                type="button"
                onClick={() => setShowPipeline((v) => !v)}
                className="self-start text-[12px] text-accent hover:underline"
              >
                {showPipeline ? "Ocultar qué pasa al iniciar" : "¿Qué pasa al iniciar?"}
              </button>
            )}
          </aside>
        </div>
      </Card>
      {!hasRun && showPipeline && <PipelinePreview project={selectedProject} brainRef={brainSolution?.id} />}
    </>
  );
}
