import { useEffect, useState } from "react";
import { Play, ChevronDown, Check, SlidersHorizontal } from "lucide-react";
import {
  getConstitution,
  getConstitutions,
  getRuns,
  getProjects,
  saveWorkspace,
  startRun,
} from "../api";
import { Card } from "./ui/card";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { cn } from "../lib/utils";
import WorkspaceRepo from "./WorkspaceRepo";
import CerebroPicker from "./CerebroPicker";
import TeamChain from "./TeamChain";
import PipelinePreview from "./PipelinePreview";

// Cuándo conviene cada stack, en palabras de quien corre la demo. Un perfil
// nuevo en constitutions/ sin entrada aquí igual aparece (con su label).
const STACK_HINTS = {
  default: "Scripts y utilidades en Python, sin framework. Úsalo si no calza con otro.",
  "api-python": "Servicios y endpoints backend con FastAPI.",
  "frontend-react": "Pantallas, formularios y componentes de UI en React.",
  "agente-langgraph": "Agente conversacional con LangGraph: API FastAPI, chat visual y observabilidad.",
  "agente-maf": "Agente conversacional con Microsoft Agent Framework: API FastAPI, chat visual y observabilidad.",
};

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

const shorten = (text, n) => (text && text.length > n ? `${text.slice(0, n - 1)}…` : text || "");

function formatDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("es-PE", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

// Recetas del stack (skills/<id>/) que reciben los agentes.
function SkillsLine({ skills }) {
  if (!skills?.length) return null;
  return (
    <div className="mt-1 text-[11px] text-muted-foreground">
      <span className="font-medium text-foreground">Skills ({skills.length}):</span>{" "}
      {skills.map((s) => s.name).join(" · ")}
    </div>
  );
}

function Section({ n, title, hint, children, className }) {
  return (
    <section className={cn("flex min-w-0 flex-col gap-2", className)}>
      <div className="flex items-baseline gap-2">
        <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-accent text-[11px] font-bold text-accent-foreground">
          {n}
        </span>
        <h3 className="text-[13px] font-semibold text-foreground">{title}</h3>
        {hint && <span className="text-[11px] text-muted-foreground">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

function Segmented({ value, onChange, options }) {
  return (
    <div className="inline-flex rounded-md border border-border bg-panel-2 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          className={cn(
            "rounded-[5px] px-3 py-1.5 text-[12px] font-medium transition-colors",
            value === o.value ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:text-foreground"
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// Tarjetas seleccionables, una por perfil de constitutions/*.md, con su
// descripción y las reglas completas a un clic.
function StackPicker({ constitutions, value, onChange }) {
  const [rules, setRules] = useState({});
  const [openId, setOpenId] = useState(null);

  function toggleRules(id) {
    setOpenId((prev) => (prev === id ? null : id));
    if (rules[id] === undefined) {
      getConstitution(id)
        .then((d) => setRules((r) => ({ ...r, [id]: d.constitution || "(vacío)" })))
        .catch(() => setRules((r) => ({ ...r, [id]: "no se pudo cargar" })));
    }
  }

  return (
    <div className="flex flex-col gap-1.5">
      <div className="grid gap-1.5 sm:grid-cols-3">
        {constitutions.map((c) => {
          const selected = c.id === value;
          return (
            <div
              key={c.id}
              role="radio"
              aria-checked={selected}
              tabIndex={0}
              onClick={() => onChange(c.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onChange(c.id))}
              className={cn(
                "flex cursor-pointer flex-col gap-1 rounded-md border bg-panel px-2.5 py-2 text-left transition-colors",
                selected ? "border-accent ring-1 ring-accent" : "border-border hover:border-accent/50"
              )}
            >
              <span className="flex items-start justify-between gap-1.5 text-[12px] font-semibold text-foreground">
                {c.label}
                {selected && <Check className="size-3.5 shrink-0 text-accent" />}
              </span>
              <span className="text-[11px] leading-snug text-muted-foreground">
                {STACK_HINTS[c.id] || `Reglas en constitutions/${c.id}.md`}
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  toggleRules(c.id);
                }}
                className="mt-auto self-start text-[11px] text-accent hover:underline"
              >
                {openId === c.id ? "Ocultar reglas" : "Ver reglas"}
              </button>
            </div>
          );
        })}
      </div>
      {openId && (
        <pre className="m-0 max-h-[220px] overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-background p-2.5 text-[11px]">
          {rules[openId] ?? "cargando…"}
        </pre>
      )}
    </div>
  );
}

// `projectId` vive en App: es el mismo workspace que mira la corrida en vivo y
// el que se configura en la pestaña Workspace.
export default function RunForm({
  status,
  running,
  projectId,
  onProjectChange: setProjectId,
  projectsVersion,
  onProjectsChanged,
  onConfigure,
  prefill,
  hasRun,
}) {
  const [mode, setMode] = useState("live");
  const [requirement, setRequirement] = useState("");
  // Solución del Cerebro CIX elegida como requerimiento de origen (o null)
  const [brainSolution, setBrainSolution] = useState(null);
  const [runs, setRuns] = useState([]);
  const [sourceRunId, setSourceRunId] = useState("");
  const [speed, setSpeed] = useState(1);
  const [error, setError] = useState(null);
  const [fieldError, setFieldError] = useState(null);
  const [starting, setStarting] = useState(false);
  const [constitutions, setConstitutions] = useState([]);
  const [constitutionId, setConstitutionId] = useState("default");
  const [includeDeploy, setIncludeDeploy] = useState(true);
  const [collapsed, setCollapsed] = useState(false);

  const [projects, setProjects] = useState([]);
  const [changingStack, setChangingStack] = useState(false);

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
    getConstitutions().then((data) => {
      const list = data.constitutions || [];
      setConstitutions(list);
      setConstitutionId((prev) => (list.some((c) => c.id === prev) ? prev : (list[0] && list[0].id) || "default"));
    });
    refreshProjects();
  }, []);

  // Al arrancar una corrida el formulario se pliega a una barra: el chat sube a la vista.
  useEffect(() => {
    if (running) setCollapsed(true);
  }, [running]);

  // "Repetir" desde el Historial: trae el requerimiento y abre el formulario.
  useEffect(() => {
    if (!prefill?.text) return;
    setMode("live");
    setRequirement(prefill.text);
    setCollapsed(false);
  }, [prefill]);

  // otro workspace puede tener otro perfil del cerebro: la Solución elegida se suelta
  useEffect(() => setBrainSolution(null), [projectId]);

  const selectedProject = projects.find((p) => p.id === projectId);
  // Stack fijado en la primera corrida del workspace (config.stack): no se vuelve a pedir.
  const savedStack = selectedProject?.config?.stack || "";
  // 1 workspace = 1 producto: con corridas, el stack ya no se cambia (backend: 409).
  const stackLocked = Boolean(savedStack && selectedProject?.run_count);

  const suggestedStack = selectedProject?.suggested_stack || "";
  useEffect(() => {
    if (savedStack) setConstitutionId(savedStack);
    else if (suggestedStack) setConstitutionId(suggestedStack);
    setChangingStack(false);
  }, [savedStack, suggestedStack, projectId]);

  async function handleStackChange(id) {
    setConstitutionId(id);
    // Sin stack guardado todavía, lo fija el backend al iniciar la primera corrida.
    if (!selectedProject || !savedStack) return;
    const { ok, data } = await saveWorkspace(projectId, { config: { stack: id } });
    if (!ok) return setError(data.error || "no se pudo guardar el stack del workspace");
    setChangingStack(false);
    refreshProjects();
    onProjectsChanged?.();
  }

  // Aviso: con el stack equivocado los agentes no reciben los skills que corresponden.
  const guessedStack = guessStack(requirement);
  const guessedProfile = constitutions.find((c) => c.id === guessedStack);
  const activeStack = savedStack && !changingStack ? savedStack : constitutionId;
  const stackMismatch = Boolean(
    selectedProject && !selectedProject.config?.constitution && guessedProfile && guessedStack !== activeStack
  );
  // Con workspace, el backend decide Deploy por el rol DevOps (orchestrator.run_live), no por la casilla.
  const deployByWorkspace = Boolean(selectedProject);
  const effectiveDeploy = deployByWorkspace ? selectedProject.active_roles.includes("devops") : includeDeploy;
  // Constitution escrita por el equipo en la pestaña Workspace: reemplaza al perfil de stack.
  const ownConstitution = selectedProject?.config?.constitution || "";
  const stackLabel = ownConstitution
    ? "Constitution del workspace"
    : constitutions.find((c) => c.id === constitutionId)?.label || constitutionId;
  const replayRun = runs.find((r) => r.run_id === sourceRunId);

  useEffect(() => {
    if (mode !== "replay") return;
    getRuns().then((data) => {
      const list = data.runs || [];
      setRuns(list);
      setSourceRunId((prev) => prev || (list[0] && list[0].run_id) || "");
    });
  }, [mode]);

  async function handleStart() {
    setError(null);
    setFieldError(null);
    const body = { mode, speed: parseFloat(speed) || 1 };
    if (mode === "live") {
      const req = requirement.trim();
      if (!req) {
        setFieldError("Describe qué quieres que construya el equipo de agentes.");
        return;
      }
      if (!projectId) {
        setFieldError("Elige el workspace de tu equipo (pestaña Workspace) antes de correr.");
        return;
      }
      body.requirement = req;
      body.constitution_id = constitutionId;
      body.include_deploy = includeDeploy;
      body.project_id = projectId || null;
      if (brainSolution) body.brain_ref = brainSolution.id;
    } else {
      if (!sourceRunId) {
        setFieldError("No hay corridas grabadas para reproducir.");
        return;
      }
      body.source_run_id = sourceRunId;
      // el replay se le reemite al workspace que lo pide, no a todos
      body.project_id = projectId || null;
    }
    setStarting(true);
    const { ok, data } = await startRun(body);
    setStarting(false);
    if (!ok) setError(data.error || "error desconocido");
  }

  const busy = running || starting;
  const summary =
    mode === "live"
      ? [
          "Live",
          selectedProject ? `Workspace ${selectedProject.name}` : "Sin workspace",
          stackLabel,
          effectiveDeploy ? "con Deploy" : "sin Deploy",
        ]
      : ["Replay", replayRun ? shorten(replayRun.requirement || replayRun.run_id, 48) : "sin corrida", `×${speed}`];

  // Panel de la derecha: lo que va a correr y qué falta para iniciar.
  const reqText = requirement.trim();
  const checks = [
    {
      ok: Boolean(selectedProject),
      label: "Workspace",
      value: selectedProject ? selectedProject.name : "Elige uno arriba del menú",
      action: !selectedProject && { text: "Ir a Workspace", onClick: onConfigure },
    },
    {
      ok: Boolean(reqText),
      label: "Requerimiento",
      value: brainSolution
        ? `${brainSolution.id} del Cerebro CIX`
        : reqText
          ? `${reqText.length} caracteres`
          : "Escribe qué quieres construir",
    },
    {
      ok: Boolean(selectedProject),
      label: "Stack",
      value: selectedProject ? stackLabel : "Se elige con el workspace",
    },
    {
      ok: true,
      label: "Deploy",
      value: effectiveDeploy ? "Incluido (checklist simulado)" : "Sin fase Deploy",
    },
  ];
  const ready = Boolean(selectedProject && reqText);
  const readyPanel = (
    <aside className="flex flex-col gap-3 rounded-lg border border-border bg-panel-2 p-3 lg:sticky lg:top-0">
      <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
        {ready ? "Listo para iniciar" : "Antes de iniciar"}
      </div>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {checks.map((c) => (
          <li key={c.label} className="flex items-start gap-2">
            <span
              className={cn(
                "mt-px flex size-4 shrink-0 items-center justify-center rounded-full text-[10px]",
                c.ok ? "bg-ok text-white" : "border border-dashed border-muted-foreground"
              )}
            >
              {c.ok && <Check className="size-3" />}
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="text-[10.5px] text-muted-foreground">{c.label}</span>
              <span className={cn("truncate text-[12.5px] font-medium", c.ok ? "text-foreground" : "text-muted-foreground")}>
                {c.value}
              </span>
              {c.action && (
                <button type="button" onClick={c.action.onClick} className="self-start text-[11px] text-accent hover:underline">
                  {c.action.text} →
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>

      {selectedProject && (
        <div className="flex flex-col gap-1.5 border-t border-border pt-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10.5px] text-muted-foreground">Equipo, en este orden</span>
            <button type="button" onClick={onConfigure} className="flex items-center gap-1 text-[11px] text-accent hover:underline">
              <SlidersHorizontal className="size-3" /> Configurar
            </button>
          </div>
          <TeamChain project={selectedProject} size="sm" />
          <WorkspaceRepo repo={selectedProject.repo} />
          <span className="text-[11px] text-muted-foreground">
            {selectedProject.run_count
              ? `Corrida #${selectedProject.run_count + 1}: itera sobre el código de la última completa.`
              : "Primera corrida: arma la primera versión del producto."}
          </span>
        </div>
      )}

      <Button variant="cta" className="h-10 w-full text-[13px]" onClick={handleStart} disabled={busy || !ready}>
        <Play className="size-4" /> {running ? "Corriendo…" : starting ? "Iniciando…" : "Iniciar corrida"}
      </Button>
      {(error || (status && status !== "listo")) && (
        <div className="flex items-center justify-between gap-2">
          <span className={cn("text-[11.5px]", error ? "text-err" : "text-muted-foreground")}>
            {error ? `error: ${error}` : status}
          </span>
          {status && status !== "listo" && !running && (
            <Button variant="ghost" size="sm" onClick={() => setCollapsed(true)}>
              Ver corrida
            </Button>
          )}
        </div>
      )}
    </aside>
  );

  if (collapsed) {
    return (
      <Card className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 sm:py-3">
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          className="flex items-center gap-1.5 text-[12.5px] font-semibold text-accent hover:underline"
        >
          <ChevronDown className="size-3.5" />
          {running ? "Corrida en curso" : "Nueva corrida"}
        </button>
        {mode === "live" && requirement && (
          <span className="min-w-0 flex-1 truncate text-[12.5px] text-foreground" title={requirement}>
            “{requirement}”
          </span>
        )}
        <span className="text-[11.5px] text-muted-foreground">{summary.join(" · ")}</span>
        <span className={cn("ml-auto text-[11.5px]", error ? "text-err" : "text-muted-foreground")}>
          {error ? `error: ${error}` : status || "listo"}
        </span>
      </Card>
    );
  }

  return (
    <>
    <Card>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          <Play className="size-3.5 text-accent" />
          {mode === "live" && selectedProject ? `Nueva corrida en “${selectedProject.name}”` : "Correr el pipeline"}
        </h2>
        <Segmented
          value={mode}
          onChange={(v) => {
            setMode(v);
            setFieldError(null);
          }}
          options={[
            { value: "live", label: "Live · con tu API key" },
            { value: "replay", label: "Replay · corrida grabada" },
          ]}
        />
      </div>

      {mode === "live" ? (
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="flex min-w-0 flex-col gap-5">
            <Section n={1} title="¿Qué quieres construir?">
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
                className={cn("min-h-[132px]", fieldError && "border-err")}
                placeholder="Describe el requerimiento en una línea o un párrafo…"
                value={requirement}
                onChange={(e) => {
                  setRequirement(e.target.value);
                  if (fieldError) setFieldError(null);
                }}
              />
              <div className="flex items-start justify-between gap-2">
                {fieldError ? (
                  <span className="text-[11.5px] text-err">{fieldError}</span>
                ) : (
                  <span className="text-[11px] text-muted-foreground">Sé concreto: entrada, salida y reglas clave.</span>
                )}
                <span className="shrink-0 text-[10.5px] text-muted-foreground">{requirement.length} car.</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <span className="text-[11px] text-muted-foreground">Ejemplos:</span>
                {EXAMPLES.map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    onClick={() => {
                      setRequirement(ex);
                      setFieldError(null);
                    }}
                    className="rounded-full border border-border bg-panel-2 px-2 py-0.5 text-left text-[11px] text-muted-foreground hover:border-accent hover:text-accent"
                  >
                    {shorten(ex, 44)}
                  </button>
                ))}
              </div>
            </Section>

          <Section n={2} title="¿Con qué stack?" hint="Reglas (Constitution) que siguen los agentes">
            {ownConstitution ? (
              <div className="rounded-md border border-accent bg-panel px-2.5 py-2">
                <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-foreground">
                  Constitution del workspace
                  <button type="button" onClick={onConfigure} className="text-[11px] font-normal text-accent hover:underline">
                    Editar
                  </button>
                </div>
                <pre className="m-0 mt-1 max-h-[120px] overflow-auto whitespace-pre-wrap break-words text-[11px] text-muted-foreground">
                  {ownConstitution}
                </pre>
              </div>
            ) : !selectedProject ? (
              <span className="text-[11.5px] text-muted-foreground">El stack se elige con el workspace.</span>
            ) : savedStack && !changingStack ? (
              <div className="rounded-md border border-accent bg-panel px-2.5 py-2">
                <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-foreground">
                  <span className="flex items-center gap-1.5">
                    <Check className="size-3.5 text-accent" />
                    {constitutions.find((c) => c.id === savedStack)?.label || savedStack}
                  </span>
                  {!stackLocked && (
                    <button
                      type="button"
                      onClick={() => setChangingStack(true)}
                      className="text-[11px] font-normal text-accent hover:underline"
                    >
                      Cambiar stack
                    </button>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">
                  {stackLocked ? (
                    <>
                      Fijo desde la primera corrida (un repo, un stack). Para otro stack,{" "}
                      <button type="button" onClick={onConfigure} className="text-accent hover:underline">
                        duplica el workspace
                      </button>
                      .
                    </>
                  ) : (
                    `Stack del workspace “${selectedProject.name}”: lo usan todas sus corridas.`
                  )}
                </div>
                <SkillsLine skills={constitutions.find((c) => c.id === savedStack)?.skills} />
              </div>
            ) : (
              <>
                <StackPicker constitutions={constitutions} value={constitutionId} onChange={handleStackChange} />
                <SkillsLine skills={constitutions.find((c) => c.id === constitutionId)?.skills} />
                {selectedProject && (
                  <span className="text-[11px] text-muted-foreground">
                    {savedStack
                      ? "Al elegir otro, queda como el stack del workspace para las próximas corridas."
                      : suggestedStack
                        ? "Preseleccionado: el stack de su producto actual (última corrida). Se fija al iniciar y después no se vuelve a pedir."
                        : "Se guarda en el workspace al iniciar su primera corrida: después no se vuelve a pedir."}
                  </span>
                )}
              </>
            )}
            {stackMismatch && (
              <div className="rounded-md border border-warn px-2.5 py-1.5 text-[11.5px] text-foreground">
                Tu pedido parece de <strong>{guessedProfile.label}</strong>, pero este workspace usa{" "}
                <strong>{constitutions.find((c) => c.id === activeStack)?.label || activeStack}</strong>: los agentes no
                recibirán los skills de {guessedProfile.label}.{" "}
                {stackLocked ? (
                  <button type="button" onClick={onConfigure} className="text-accent hover:underline">
                    Duplica el workspace para usar otro stack.
                  </button>
                ) : (
                  <button
                    type="button"
                    className="text-accent hover:underline"
                    onClick={() => {
                      setChangingStack(true);
                      handleStackChange(guessedStack);
                    }}
                  >
                    Usar {guessedProfile.label}
                  </button>
                )}
              </div>
            )}
            <label
              className={cn(
                "flex items-center gap-2 text-[11.5px] text-muted-foreground",
                deployByWorkspace && "opacity-70"
              )}
            >
              <input
                type="checkbox"
                className="accent-accent"
                checked={effectiveDeploy}
                disabled={deployByWorkspace}
                onChange={(e) => setIncludeDeploy(e.target.checked)}
              />
              {deployByWorkspace
                ? `Fase Deploy: la define el workspace (DevOps ${effectiveDeploy ? "activo" : "inactivo"})`
                : "Incluir fase Deploy (checklist simulado, no despliega nada real)"}
            </label>
          </Section>
          </div>
          {readyPanel}
        </div>
      ) : (
        <Section n={1} title="¿Qué corrida reproducir?" hint="Sin API key: repite los eventos tal como se grabaron">
          <div className="flex flex-wrap items-end gap-2.5">
            <div className="flex min-w-[240px] flex-1 flex-col gap-1">
              <Label className="text-[11.5px]">Corrida grabada</Label>
              <Select value={sourceRunId} onValueChange={setSourceRunId}>
                <SelectTrigger>
                  <SelectValue placeholder="No hay corridas grabadas" />
                </SelectTrigger>
                <SelectContent>
                  {runs.map((r) => (
                    <SelectItem key={r.run_id} value={r.run_id}>
                      {shorten(r.requirement || r.run_id, 70)} · {formatDate(r.created_at)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="replay-speed" className="text-[11.5px]">
                Velocidad
              </Label>
              <Input
                id="replay-speed"
                type="number"
                min="0.25"
                max="8"
                step="0.25"
                className="w-[90px]"
                value={speed}
                onChange={(e) => setSpeed(e.target.value)}
              />
            </div>
          </div>
          {fieldError && <span className="text-[11.5px] text-err">{fieldError}</span>}
        </Section>
      )}

      {mode !== "live" && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-border pt-3">
          <span className="min-w-0 flex-1 text-[11.5px] text-muted-foreground">{summary.join(" · ")}</span>
          <span className={cn("text-[11.5px]", error ? "text-err" : "text-muted-foreground")}>
            {error ? `error: ${error}` : status || "listo"}
          </span>
          {status && status !== "listo" && !running && (
            <Button variant="ghost" size="sm" onClick={() => setCollapsed(true)}>
              Ver corrida
            </Button>
          )}
          <Button
            variant="cta"
            onClick={handleStart}
            disabled={busy || (mode === "live" && (!selectedProject || !requirement.trim()))}
            title={
              mode !== "live"
                ? undefined
                : !selectedProject
                  ? "Elige un workspace arriba del menú"
                  : !requirement.trim()
                    ? "Escribe qué quieres construir"
                    : undefined
            }
          >
            <Play className="size-3.5" /> {running ? "Corriendo…" : "Iniciar"}
          </Button>
        </div>
      )}
    </Card>
    {mode === "live" && !hasRun && <PipelinePreview project={selectedProject} brainRef={brainSolution?.id} />}
    </>
  );
}
