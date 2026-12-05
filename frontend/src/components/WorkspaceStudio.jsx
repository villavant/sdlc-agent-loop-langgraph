import { useEffect, useState } from "react";
import {
  SlidersHorizontal,
  Plus,
  Trash2,
  FlaskConical,
  Save,
  PlugZap,
  Play,
  Pencil,
  RotateCcw,
  ShieldCheck,
  Copy,
  FolderOpen,
  FolderPlus,
  ChevronLeft,
  ChevronRight,
  Undo2,
} from "lucide-react";
import {
  createProject,
  duplicateWorkspace,
  getConstitution,
  getConstitutions,
  getProjects,
  getRoles,
  saveWorkspace,
  testGuardrails,
  testWorkspaceLlm,
} from "../api";
import { Card, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { cn } from "../lib/utils";
import WorkspaceRepo from "./WorkspaceRepo";
import CustomRolesCard from "./CustomRolesCard";
import TeamChain from "./TeamChain";

// Lo que un grupo decide para SU equipo de agentes, sin tocar código:
// Constitution, ficha de cada rol, guardrails, límites del loop y LLM. Todo
// se guarda en el workspace y aplica desde su próxima corrida.
//
// Un workspace nuevo arranca con la configuración preestablecida (la de la
// plataforma) y lo primero que se pregunta es si se usa tal cual o se
// personaliza. Al personalizar, el editor ya viene lleno con esa
// configuración: el equipo cambia lo que quiera en vez de escribir de cero,
// y solo lo que cambió se guarda.

const selectClass =
  "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent";

const ACTION_LABEL = { bloquea: "bloquea", avisa: "avisa", pide_aprobacion: "pide aprobación" };
const ACTION_HELP = {
  bloquea: "Bloquear: la entrega se rechaza",
  avisa: "Avisar: sigue y deja una alerta",
  pide_aprobacion: "Pedir aprobación: una persona decide",
};
const RESULT_LABEL = { allow: "no se dispara", warn: "avisa", ask: "pide aprobación", block: "bloquea" };

// Puntos de partida para los datos sensibles de los casos del taller.
const RULE_PRESETS = [
  { nombre: "numero-de-tarjeta", etapa: "entrada", tipo: "regex", patron: "\\b(?:\\d[ -]?){13,19}\\b", accion: "bloquea" },
  { nombre: "dni", etapa: "entrada", tipo: "regex", patron: "\\b\\d{8}\\b", accion: "pide_aprobacion" },
  { nombre: "numero-de-cuenta", etapa: "entrada", tipo: "regex", patron: "\\b\\d{3}-\\d{7,8}-\\d-\\d{2}\\b", accion: "bloquea" },
  { nombre: "ingresos", etapa: "salida", tipo: "palabras", patron: "sueldo, salario, ingresos mensuales", accion: "avisa" },
];

const DEFAULT_LOOP = {
  max_review_cycles: 2,
  max_validation_retries: 2,
  human_on_block: true,
  require_approval: false,
  context_budget: null,
};
// Respaldo si el servidor es anterior a los skills propios (la API trae los límites reales).
const SKILL_LIMITS = { max: 8, name_chars: 80, summary_chars: 300, body_chars: 4000 };
// null = el global (ruedita / .env) o, si no hay, el del proveedor
const BUDGET_OPTIONS = [null, 8000, 16000, 32000, 64000, 128000, 200000];
const fmtBudget = (n) => (n == null ? "el del servidor (según el proveedor)" : `${n / 1000}K tokens`);

// Secciones que hacen que un workspace deje de ser "el preestablecido" (el LLM no cuenta).
const CUSTOM_SECTIONS = ["constitution", "roles", "guardrails", "loop", "skills", "pipeline"];
const isCustomized = (project) => CUSTOM_SECTIONS.some((key) => project?.config?.[key]);

// Pasos de la personalización, en el orden en que se recorren.
const STEPS = [
  { id: "constitution", label: "Constitution" },
  { id: "roles", label: "Agentes" },
  { id: "pipeline", label: "Roles extra" },
  { id: "skills", label: "Skills" },
  { id: "guardrails", label: "Guardrails" },
  { id: "attempts", label: "Intentos" },
  { id: "human", label: "Aprobaciones" },
  { id: "llm", label: "LLM" },
];

function Stepper({ steps, current, onSelect }) {
  return (
    <ol className="m-0 flex list-none flex-wrap gap-1.5 p-0">
      {steps.map((s, i) => {
        const active = s.id === current;
        return (
          <li key={s.id}>
            <button
              type="button"
              onClick={() => onSelect(s.id)}
              className={cn(
                "flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-[12px] font-medium transition-colors",
                active ? "border-accent bg-panel text-foreground" : "border-border bg-panel-2 text-muted-foreground hover:text-foreground"
              )}
            >
              <span
                className={cn(
                  "flex size-5 items-center justify-center rounded-full text-[10.5px] font-bold",
                  active ? "bg-accent text-accent-foreground" : "border border-border bg-panel"
                )}
              >
                {i + 1}
              </span>
              {s.label}
              {s.changed && <span className="size-1.5 rounded-full bg-cta" title="Con cambios respecto de la preestablecida" />}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Block({ title, hint, children }) {
  return (
    <Card>
      <CardTitle className="mb-1 flex items-center gap-1.5">{title}</CardTitle>
      {hint && <p className="m-0 mb-3 text-[11.5px] text-muted-foreground">{hint}</p>}
      {children}
    </Card>
  );
}

function Counter({ value, max }) {
  return (
    <span className={cn("text-[10.5px]", value.length > max ? "text-err" : "text-muted-foreground")}>
      {value.length} / {max}
    </span>
  );
}

// Skills del workspace: los del stack (se pueden desactivar) y los propios (se pueden agregar).
function SkillsCard({ stackId, profiles, roles, value, onChange, limits, canPickStack, onStackChange }) {
  const roleName = (id) => roles.find((r) => r.id === id)?.name || id;
  const profile = profiles.find((p) => p.id === stackId);
  const disabled = new Set(value.disabled);
  const toggle = (key) => {
    const next = new Set(disabled);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    onChange({ ...value, disabled: [...next] });
  };
  // Editar un skill de la plataforma = quitarlo y dejar una copia propia, ya con su texto, para modificarla.
  const editCopy = (key, s) =>
    onChange({
      disabled: [...new Set([...value.disabled, key])],
      custom: [...value.custom, { nombre: s.name, roles: s.roles, resumen: s.summary, cuerpo: s.body || "" }],
    });
  const setCustom = (i, patch) =>
    onChange({ ...value, custom: value.custom.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  const toggleRole = (i, id) => {
    const current = value.custom[i].roles;
    setCustom(i, { roles: current.includes(id) ? current.filter((r) => r !== id) : [...current, id] });
  };
  const addCustom = () =>
    onChange({ ...value, custom: [...value.custom, { nombre: "", roles: ["developer"], resumen: "", cuerpo: "" }] });
  const removeCustom = (i) => onChange({ ...value, custom: value.custom.filter((_, j) => j !== i) });

  return (
    <Block
      title="Skills del workspace"
      hint="Un skill es una receta de cómo hacer bien las cosas (plantillas, patrones, checklists). La Constitution dice qué es obligatorio; el skill dice cómo. Quita los que no te sirvan, edítalos o agrega los de tu equipo: cada skill llega solo a los roles que indiques."
    >
      <div className="mb-3 flex flex-wrap items-center gap-2 text-[12px]">
        <span className="font-semibold text-foreground">Stack del producto:</span>
        {canPickStack ? (
          <select className={selectClass} value={stackId || ""} onChange={(e) => onStackChange(e.target.value)}>
            <option value="">Elige un stack…</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label || p.id}
              </option>
            ))}
          </select>
        ) : (
          <strong className="text-foreground">{profile?.label || stackId}</strong>
        )}
        <span className="text-muted-foreground">
          {canPickStack ? "Define los skills de la plataforma; queda fijo desde la primera corrida." : "Fijo desde la primera corrida (para otro stack, duplica el workspace)."}
        </span>
      </div>
      <div className="mb-1.5 text-[12.5px] font-semibold text-foreground">De la plataforma</div>
      {stackId ? (
        profile?.skills?.length ? (
          <>
            <div className="mb-2 text-[11.5px] text-muted-foreground">
              Origen: carpeta <code className="font-mono text-foreground">skills/{stackId}/</code> de la plataforma ({profile.skills.length}{" "}
              archivos .md), según el stack <strong className="text-foreground">{profile.label || stackId}</strong>. Con un presupuesto de contexto chico solo se envía el resumen de cada uno.
            </div>
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
              {profile.skills.map((s) => {
                const key = `${stackId}/${s.id}`;
                const off = disabled.has(key);
                return (
                  <li key={s.id} className={cn("rounded-md border border-border bg-panel-2 p-2 text-[12px]", off && "opacity-60")}>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={cn("font-semibold text-foreground", off && "line-through")}>{s.name}</span>
                      {s.roles.map((r) => (
                        <Badge key={r}>{roleName(r)}</Badge>
                      ))}
                      {off && <span className="text-[10.5px] text-muted-foreground">quitado: no se envía a los agentes</span>}
                      <span className="ml-auto flex gap-1">
                        {!off && (
                          <Button
                            variant="ghost"
                            size="sm"
                            title="Deja una copia propia para modificarla y quita la original"
                            disabled={value.custom.length >= limits.max}
                            onClick={() => editCopy(key, s)}
                          >
                            <Pencil className="size-3.5" /> Editar
                          </Button>
                        )}
                        <Button variant="ghost" size="sm" onClick={() => toggle(key)}>
                          {off ? (
                            <>
                              <Undo2 className="size-3.5" /> Volver a agregar
                            </>
                          ) : (
                            <>
                              <Trash2 className="size-3.5" /> Quitar
                            </>
                          )}
                        </Button>
                      </span>
                    </div>
                    <div className="mt-0.5 text-muted-foreground">{s.summary}</div>
                  </li>
                );
              })}
            </ul>
          </>
        ) : (
          <div className="text-[12px] text-muted-foreground">
            El stack <strong className="text-foreground">{profile?.label || stackId}</strong> no trae skills (no hay carpeta{" "}
            <code className="font-mono">skills/{stackId}/</code>): puedes agregar los propios aquí abajo.
          </div>
        )
      ) : (
        <div className="text-[12px] text-muted-foreground">
          Elige el stack del producto para ver los skills que trae la plataforma. Mientras tanto puedes agregar los propios aquí abajo.
        </div>
      )}

      {(value.disabled.length > 0 || value.custom.length > 0) && (
        <button
          type="button"
          className="mt-2 text-[11.5px] text-accent hover:underline"
          onClick={() => onChange({ disabled: [], custom: [] })}
        >
          Restablecer: usar solo los skills de la plataforma
        </button>
      )}

      <div className="mt-3 border-t border-border pt-3">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <span className="text-[12.5px] font-semibold text-foreground">
            Skills propios del equipo ({value.custom.length}/{limits.max}): los puedes editar aquí mismo
          </span>
          <Button variant="secondary" size="sm" onClick={addCustom} disabled={value.custom.length >= limits.max}>
            <Plus className="size-3.5" /> Agregar skill
          </Button>
        </div>
        {!value.custom.length && (
          <div className="text-[11.5px] text-muted-foreground">
            Ninguno. Un skill propio es una receta de tu equipo (convenciones, plantillas, checklist) que llega a los roles que elijas, además de los de la plataforma. Usa “Agregar skill”, o “Editar” en uno de la plataforma para partir de su texto.
          </div>
        )}
        <div className="flex flex-col gap-2">
          {value.custom.map((c, i) => (
            <div key={i} className="rounded-md border border-accent bg-panel p-2.5">
              <div className="flex items-center gap-2">
                <Input
                  placeholder="Nombre, ej. Convenciones de nuestro equipo"
                  maxLength={limits.name_chars}
                  value={c.nombre}
                  onChange={(e) => setCustom(i, { nombre: e.target.value })}
                />
                <Button variant="ghost" size="sm" title="Quitar este skill" onClick={() => removeCustom(i)}>
                  <Trash2 className="size-3.5" /> Quitar
                </Button>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]">
                <span className="text-muted-foreground">Lo reciben:</span>
                {roles.map((r) => (
                  <label key={r.id} className="flex cursor-pointer items-center gap-1">
                    <input type="checkbox" className="accent-accent" checked={c.roles.includes(r.id)} onChange={() => toggleRole(i, r.id)} />
                    {r.name}
                  </label>
                ))}
              </div>
              <Input
                className="mt-1.5"
                placeholder="Resumen de una línea (opcional): es lo que se envía si el presupuesto de contexto es chico"
                maxLength={limits.summary_chars}
                value={c.resumen}
                onChange={(e) => setCustom(i, { resumen: e.target.value })}
              />
              <Textarea
                className="mt-1.5 min-h-[110px] font-mono text-[12px]"
                placeholder={"Reglas y ejemplos que deben seguir los agentes.\nEj.: Los componentes usan nuestro Button de src/ui; los montos se muestran en soles con 2 decimales."}
                value={c.cuerpo}
                onChange={(e) => setCustom(i, { cuerpo: e.target.value })}
              />
              <div className="mt-0.5 flex items-center justify-between gap-2">
                <span className="text-[10.5px] text-muted-foreground">
                  {c.roles.length ? "" : "Elige al menos un rol: sin roles no se puede guardar el skill."}
                </span>
                <Counter value={c.cuerpo} max={limits.body_chars} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </Block>
  );
}

// Borrador editable a partir de la config guardada del workspace.
function toDraft(project) {
  const config = project?.config || {};
  return {
    projectId: project?.id,
    activeRoles: project?.active_roles || [],
    constitution: config.constitution || "",
    roles: config.roles || {},
    guardrails: config.guardrails || [],
    loop: { ...DEFAULT_LOOP, ...(config.loop || {}) },
    skills: { disabled: config.skills?.disabled || [], custom: config.skills?.custom || [] },
    stack: config.stack || "",
    ownLlm: Boolean(config.llm),
    llm: { provider: config.llm?.provider || "groq", model: config.llm?.model || "", api_key: "" },
    cerebroPerfil: config.cerebro?.perfil || "",
    pipeline: config.pipeline?.custom_roles || [],
  };
}

export default function WorkspaceStudio({ projectId, onProjectChange, projectsVersion, onProjectsChanged, onUsePreset }) {
  const [projects, setProjects] = useState([]);
  const [meta, setMeta] = useState(null); // roles, límites y proveedores (GET /api/roles)
  const [profiles, setProfiles] = useState([]);
  const [draft, setDraft] = useState(null);
  // false = se usa la configuración preestablecida (se muestra la pregunta inicial)
  const [customizing, setCustomizing] = useState(false);
  // "existing" = trabajar con uno que ya existe; "new" = crear uno
  const [mode, setMode] = useState("existing");
  const [step, setStep] = useState(STEPS[0].id);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState(null); // { ok, text }
  const [newName, setNewName] = useState("");
  const [testText, setTestText] = useState("");
  const [testEtapa, setTestEtapa] = useState("entrada");
  const [testResult, setTestResult] = useState(null);
  const [llmTest, setLlmTest] = useState(null);

  const project = projects.find((p) => p.id === projectId);

  function refresh() {
    return getProjects().then((d) => setProjects(d.projects || []));
  }

  useEffect(() => {
    getRoles().then(setMeta);
    getConstitutions().then((d) => setProfiles(d.constitutions || []));
  }, []);

  useEffect(() => {
    refresh();
  }, [projectsVersion]);

  // Sin workspaces todavía, lo único posible es crear uno.
  useEffect(() => {
    if (projects.length === 0 && !projectId) setMode("new");
  }, [projects.length, projectId]);

  useEffect(() => {
    setStep(STEPS[0].id);
  }, [projectId]);

  // Al cambiar de workspace (o al recargarlo tras guardar) se rearma el borrador.
  useEffect(() => {
    setDraft(project ? toDraft(project) : null);
    setCustomizing((prev) => isCustomized(project) || (prev && project?.id === draft?.projectId));
    setDirty(false);
    setTestResult(null);
    setLlmTest(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, project?.id, JSON.stringify(project?.config), JSON.stringify(project?.active_roles)]);

  function edit(patch) {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
    setMessage(null);
  }

  async function handleCreate() {
    const name = newName.trim();
    if (!name) return;
    const { ok, data } = await createProject(name, []);
    if (!ok) return setMessage({ ok: false, text: data.error || "no se pudo crear el workspace" });
    setNewName("");
    setMode("existing");
    await refresh();
    onProjectChange(data.id);
    onProjectsChanged?.();
  }

  // Mismo equipo y configuración, producto nuevo: sin stack, corridas, repo ni grafo.
  async function handleDuplicate() {
    const name = window.prompt("Nombre del nuevo workspace (mismo equipo, otro producto/stack):", `${project.name} · copia`);
    if (!name || !name.trim()) return;
    const { ok, data } = await duplicateWorkspace(projectId, name.trim());
    if (!ok) return setMessage({ ok: false, text: data.error || "no se pudo duplicar el workspace" });
    await refresh();
    onProjectChange(data.id);
    onProjectsChanged?.();
    setMessage({ ok: true, text: `Listo: “${data.name}” tiene la misma configuración; su stack se elige en su primera corrida.` });
  }

  async function handleSave() {
    setSaving(true);
    const llm = draft.ownLlm
      ? { provider: draft.llm.provider, model: draft.llm.model.trim(), ...(draft.llm.api_key ? { api_key: draft.llm.api_key } : {}) }
      : null;
    // De cada ficha se guarda solo lo que el equipo cambió respecto de la preestablecida.
    const roles = {};
    for (const role of meta.roles) {
      const changed = Object.entries(draft.roles[role.id] || {}).filter(
        ([key, value]) => value.trim() && value.trim() !== role.ficha_default[key]
      );
      if (changed.length) roles[role.id] = Object.fromEntries(changed);
    }
    const sameLoop = Object.entries(meta.loop_default).every(([key, value]) => draft.loop[key] === value);
    const skills = draft.skills.disabled.length || draft.skills.custom.length ? draft.skills : null;
    const stackPatch = draft.stack && draft.stack !== (project.config?.stack || "") ? { stack: draft.stack } : {};
    const cerebro = draft.cerebroPerfil.trim() ? { perfil: draft.cerebroPerfil.trim().toLowerCase() } : null;
    const { ok, data } = await saveWorkspace(projectId, {
      activeRoles: draft.activeRoles,
      // sin personalizar, lo único propio del workspace es su LLM
      config: customizing
        ? {
            constitution: draft.constitution.trim() || null,
            roles,
            guardrails: draft.guardrails,
            loop: sameLoop ? null : draft.loop,
            llm,
            skills,
            cerebro,
            pipeline: draft.pipeline.length
              ? { custom_roles: draft.pipeline.map(({ _key, ...role }) => role) }
              : null,
            ...stackPatch,
          }
        : { llm, cerebro },
    });
    setSaving(false);
    if (!ok) return setMessage({ ok: false, text: data.error || "no se pudo guardar" });
    setMessage({ ok: true, text: "Guardado. Aplica desde la próxima corrida de este workspace." });
    await refresh();
    onProjectsChanged?.();
    return true;
  }

  async function handleReset() {
    setSaving(true);
    const { ok, data } = await saveWorkspace(projectId, {
      config: { constitution: null, roles: null, guardrails: null, loop: null, skills: null, pipeline: null },
    });
    setSaving(false);
    if (!ok) return setMessage({ ok: false, text: data.error || "no se pudo restablecer" });
    setCustomizing(false);
    setMessage({ ok: true, text: "El workspace volvió a la configuración preestablecida." });
    await refresh();
    onProjectsChanged?.();
  }

  async function handleTestRules() {
    const { ok, data } = await testGuardrails(draft.guardrails, testText, testEtapa);
    setTestResult(ok ? data : { error: data.error });
  }

  async function handleTestLlm() {
    setLlmTest({ pending: true });
    if (dirty && !(await handleSave())) return setLlmTest(null);
    const { data } = await testWorkspaceLlm(projectId);
    setLlmTest(data);
  }

  const modeTile = (value, Icon, title, text, disabled = false) => (
    <button
      type="button"
      role="radio"
      aria-checked={mode === value}
      disabled={disabled}
      onClick={() => setMode(value)}
      className={cn(
        "flex min-w-[220px] flex-1 items-start gap-2.5 rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        mode === value ? "border-accent bg-panel" : "border-border bg-panel-2 hover:border-accent"
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0 text-accent" />
      <span>
        <span className="block text-[13px] font-semibold text-foreground">{title}</span>
        <span className="block text-[11.5px] text-muted-foreground">{text}</span>
      </span>
    </button>
  );

  const header = (
    <Card>
      <CardTitle className="mb-1 flex items-center gap-1.5">
        <SlidersHorizontal className="size-3.5 text-accent" /> Paso 1 · ¿Con qué workspace vas a trabajar?
      </CardTitle>
      <p className="m-0 mb-3 text-[11.5px] text-muted-foreground">
        El workspace es el espacio de tu equipo: guarda su configuración, su repo y sus corridas (1 workspace = 1 producto).
      </p>
      <div role="radiogroup" className="flex flex-wrap gap-2">
        {modeTile(
          "existing",
          FolderOpen,
          "Usar uno existente",
          projects.length ? `${projects.length} disponible${projects.length === 1 ? "" : "s"}` : "Todavía no hay ninguno",
          projects.length === 0
        )}
        {modeTile("new", FolderPlus, "Crear uno nuevo", "Parte de la configuración preestablecida")}
      </div>

      {mode === "existing" ? (
        <div className="mt-3 flex flex-col gap-1">
          <Label htmlFor="ws-select" className="text-[11.5px]">
            Workspace
          </Label>
          <select id="ws-select" className={cn(selectClass, "max-w-[480px]")} value={projectId || ""} onChange={(e) => onProjectChange(e.target.value)}>
            <option value="">Elige un workspace…</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          {project && <WorkspaceRepo repo={project.repo} className="mt-1" />}
          {project && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]">
              <span className="text-muted-foreground">
                Stack:{" "}
                <strong className="font-semibold text-foreground">
                  {profiles.find((p) => p.id === project.config?.stack)?.label ||
                    project.config?.stack ||
                    (project.run_count ? "sin fijar todavía" : "se fija en la primera corrida")}
                </strong>
                {project.config?.stack && project.run_count ? ` · fijo (${project.run_count} corridas)` : ""}
                {!project.config?.stack && project.suggested_stack
                  ? ` · se fija en la próxima corrida (sugerido: ${
                      profiles.find((p) => p.id === project.suggested_stack)?.label || project.suggested_stack
                    })`
                  : ""}
              </span>
              <button type="button" onClick={handleDuplicate} className="flex items-center gap-1 text-accent hover:underline">
                <Copy className="size-3" /> Duplicar para otro stack
              </button>
            </div>
          )}
        </div>
      ) : (
        <form
          className="mt-3 flex flex-col gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            handleCreate();
          }}
        >
          <Label htmlFor="ws-new" className="text-[11.5px]">
            Nombre del workspace nuevo
          </Label>
          <div className="flex max-w-[480px] gap-1.5">
            <Input id="ws-new" placeholder="Ej: Grupo A · Alerta de consumo" value={newName} onChange={(e) => setNewName(e.target.value)} />
            <Button type="submit" variant="secondary" disabled={!newName.trim()}>
              <Plus className="size-3.5" /> Crear
            </Button>
          </div>
          {message && !message.ok && <span className="text-[12px] text-err">{message.text}</span>}
        </form>
      )}
    </Card>
  );

  if (mode === "new" || !project || !draft || !meta) {
    return (
      <div className="flex flex-col gap-[18px]">
        {header}
        <Card className="text-[12.5px] text-muted-foreground">
          {mode === "new"
            ? "Al crearlo, el workspace queda listo para correr con la configuración preestablecida. Después decides si lo personalizas, paso a paso."
            : "Cada grupo trabaja en su propio workspace: ahí define su Constitution, la ficha de cada agente, sus guardrails, los límites del loop y con qué LLM corre. Elige uno existente para continuar."}
        </Card>
      </div>
    );
  }

  const limits = meta.limits;
  const isActive = (role) => role.mandatory || draft.activeRoles.includes(role.id);
  const toggleRole = (id) =>
    edit({ activeRoles: draft.activeRoles.includes(id) ? draft.activeRoles.filter((r) => r !== id) : [...draft.activeRoles, id] });
  const setFicha = (roleId, key, value) =>
    edit({ roles: { ...draft.roles, [roleId]: { ...(draft.roles[roleId] || {}), [key]: value } } });
  const setRule = (i, patch) => edit({ guardrails: draft.guardrails.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const addRule = (rule) => edit({ guardrails: [...draft.guardrails, rule] });
  const setLoop = (patch) => edit({ loop: { ...draft.loop, ...patch } });
  const setLlm = (patch) => edit({ llm: { ...draft.llm, ...patch } });
  const savedLlm = project.config?.llm;

  const activeNames = meta.roles.filter(isActive).map((r) => r.name);
  const loopDefault = meta.loop_default;

  // Qué pasos ya se apartan de la configuración preestablecida (punto naranja en el stepper).
  const fichaChanged = meta.roles.some((role) =>
    Object.entries(draft.roles[role.id] || {}).some(([key, value]) => value.trim() && value.trim() !== role.ficha_default[key])
  );
  const changedSteps = {
    constitution: Boolean(draft.constitution.trim()),
    roles: fichaChanged,
    pipeline: draft.pipeline.length > 0,
    skills: draft.skills.disabled.length > 0 || draft.skills.custom.length > 0,
    guardrails: draft.guardrails.length > 0,
    attempts:
      draft.loop.max_review_cycles !== loopDefault.max_review_cycles ||
      draft.loop.max_validation_retries !== loopDefault.max_validation_retries ||
      (draft.loop.context_budget ?? null) !== (loopDefault.context_budget ?? null),
    human: draft.loop.human_on_block !== loopDefault.human_on_block || draft.loop.require_approval !== loopDefault.require_approval,
    llm: draft.ownLlm,
  };
  const steps = STEPS.map((s) => ({ ...s, changed: changedSteps[s.id] }));
  const stepIndex = steps.findIndex((s) => s.id === step);
  const stackChoice = draft.stack || project.suggested_stack || null;
  const canPickStack = !(project.config?.stack && project.run_count);

  // Resumen de lo que va a correr (lo guardado): el equipo clicable y una
  // ficha por tema; cada ficha salta al paso donde se cambia.
  const saved = project.config || {};
  const goTo = (target) => {
    setCustomizing(true);
    setStep(target);
  };
  const savedLoop = { ...loopDefault, ...(saved.loop || {}) };
  const summary = [
    {
      step: "constitution",
      label: "Constitution",
      value: saved.constitution ? "Propia" : "Perfil de stack",
    },
    { step: "guardrails", label: "Guardrails", value: `${meta.builtin_guardrails.length} base + ${(saved.guardrails || []).length} propios` },
    {
      step: "human",
      label: "Aprobaciones",
      value: `${savedLoop.require_approval ? "Deploy con aprobación" : "Deploy sin preguntar"} · ${
        savedLoop.human_on_block ? "bloqueo → persona" : "bloqueo → corta"
      }`,
    },
    { step: "attempts", label: "Intentos", value: `${savedLoop.max_review_cycles} ciclos de review` },
    {
      step: "llm",
      label: "LLM",
      value: saved.llm ? `${saved.llm.provider}${saved.llm.model ? ` · ${saved.llm.model}` : ""}` : "El del servidor",
    },
    { step: "llm", label: "Cerebro CIX", value: saved.cerebro?.perfil ? `Perfil ${saved.cerebro.perfil}` : "Perfil global" },
  ];
  const overviewCard = (
    <Card>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <CardTitle className="flex items-center gap-1.5">Tu equipo en “{project.name}”</CardTitle>
        <span className="text-[11px] text-muted-foreground">
          {project.run_count ? `${project.run_count} corrida(s)` : "Sin corridas todavía"} · haz clic en un rol o ficha para cambiarlo
        </span>
      </div>
      <TeamChain project={project} onSelect={(target) => goTo(target)} />
      <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {summary.map((item) => (
          <button
            key={item.label}
            type="button"
            onClick={() => goTo(item.step)}
            className="rounded-md border border-border bg-panel-2 px-2.5 py-2 text-left hover:border-accent"
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">{item.label}</div>
            <div className="text-[12px] font-medium text-foreground">{item.value}</div>
          </button>
        ))}
      </div>
    </Card>
  );

  const presetCard = (
    <Card className="border-accent">
      <CardTitle className="mb-1 flex items-center gap-1.5">
        <ShieldCheck className="size-3.5 text-accent" /> Paso 2 · ¿Usas la configuración preestablecida o la personalizas?
      </CardTitle>
      <p className="m-0 mb-3 text-[12.5px] text-muted-foreground">
        “{project.name}” ya tiene una configuración preestablecida y puede correr tal cual. Si la personalizas, partes
        de esa misma configuración y cambias solo lo que quieras.
      </p>
      <div className="grid gap-3 text-[12px] md:grid-cols-3">
        <div className="rounded-md border border-border bg-panel-2 p-2.5">
          <div className="mb-1 font-semibold text-foreground">Agentes</div>
          <div className="text-muted-foreground">
            {activeNames.join(", ")}. Cada uno con su ficha preestablecida (objetivo, puede, no puede, listo cuando).
          </div>
        </div>
        <div className="rounded-md border border-border bg-panel-2 p-2.5">
          <div className="mb-1 font-semibold text-foreground">Guardrails</div>
          <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-muted-foreground">
            {meta.builtin_guardrails.map((g, i) => (
              <li key={i}>
                <span className="font-semibold text-accent">SI</span> {g.si}{" "}
                <span className="font-semibold text-accent">ENTONCES</span> {g.entonces}.
              </li>
            ))}
          </ul>
        </div>
        <div className="rounded-md border border-border bg-panel-2 p-2.5">
          <div className="mb-1 font-semibold text-foreground">Loop</div>
          <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-muted-foreground">
            <li>
              Si el Review gate bloquea {loopDefault.max_review_cycles} veces,{" "}
              {loopDefault.human_on_block ? "decide una persona" : "la corrida se corta"}.
            </li>
            <li>
              Si el Review gate pasa, {loopDefault.require_approval ? "una persona aprueba el Deploy" : "sigue sin preguntar"}.
            </li>
            <li>Una entrega inválida se pide de nuevo hasta {loopDefault.max_validation_retries} veces.</li>
            <li>Constitution: el perfil de stack que elijas al correr.</li>
          </ul>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="cta" onClick={onUsePreset}>
          <Play className="size-3.5" /> Usar la preestablecida y correr
        </Button>
        <Button variant="secondary" onClick={() => setCustomizing(true)}>
          <Pencil className="size-3.5" /> Personalizar a partir de ella
        </Button>
      </div>
    </Card>
  );

  return (
    <div className="flex flex-col gap-[18px]">
      {header}
      {overviewCard}
      {!customizing && presetCard}

      {customizing && (
        <Card>
          <CardTitle className="mb-1 flex items-center gap-1.5">
            <Pencil className="size-3.5 text-accent" /> Paso 3 · Personaliza “{project.name}”, un tema a la vez
          </CardTitle>
          <p className="m-0 mb-3 text-[11.5px] text-muted-foreground">
            Partes de la configuración preestablecida. El punto naranja marca lo que ya cambiaste; puedes saltar entre pasos y
            guardar al final.
          </p>
          <Stepper steps={steps} current={step} onSelect={setStep} />
        </Card>
      )}

      {customizing && step === "constitution" && (
      <Block
        title="Constitution"
        hint="Las reglas no negociables del equipo. Todos los agentes las reciben en cada fase. Vacía = se usa el perfil de stack que elijas al correr."
      >
        <Textarea
          className="min-h-[150px] font-mono text-[12px]"
          placeholder={"# Constitution — Grupo A\n1. Nunca se registra el número de tarjeta completo.\n2. Python sin frameworks.\n3. Toda función con lógica lleva un test."}
          value={draft.constitution}
          onChange={(e) => edit({ constitution: e.target.value })}
        />
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
          <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            Partir de un perfil:
            {profiles.map((p) => (
              <button
                key={p.id}
                type="button"
                className="rounded-full border border-border bg-panel-2 px-2 py-0.5 hover:border-accent hover:text-accent"
                onClick={() => getConstitution(p.id).then((d) => edit({ constitution: d.constitution || "" }))}
              >
                {p.label}
              </button>
            ))}
          </span>
          <Counter value={draft.constitution} max={limits.constitution_chars} />
        </div>
      </Block>
      )}

      {customizing && step === "roles" && (
      <Block
        title="Agentes"
        hint="Una ficha por rol, ya llena con la preestablecida: cambia lo que quieras. Qué recibe y qué entrega lo fija el pipeline. Un campo vacío vuelve al texto preestablecido."
      >
        <div className="grid gap-3 lg:grid-cols-2">
          {meta.roles.map((role) => {
            const active = isActive(role);
            // lo que el equipo ya cambió, y debajo la ficha preestablecida
            const ficha = { ...role.ficha_default, ...(draft.roles[role.id] || {}) };
            const changed = (key) => ficha[key].trim() !== role.ficha_default[key];
            return (
              <div key={role.id} className={cn("rounded-md border border-border bg-panel-2 p-3", !active && "opacity-60")}>
                <label className="flex items-center gap-2 text-[13px] font-semibold text-foreground">
                  <input
                    type="checkbox"
                    className="accent-accent"
                    checked={active}
                    disabled={role.mandatory}
                    onChange={() => toggleRole(role.id)}
                  />
                  {role.name}
                  <Badge className="px-2 py-0.5 text-[10px]">{role.sdd_phase}</Badge>
                  {role.mandatory && <span className="text-[10px] font-normal text-muted-foreground">obligatorio</span>}
                </label>
                <dl className="my-2 grid grid-cols-[64px_1fr] gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                  <dt className="font-semibold">Recibe</dt>
                  <dd className="m-0">{role.recibe}</dd>
                  <dt className="font-semibold">Entrega</dt>
                  <dd className="m-0">{role.entrega}</dd>
                </dl>
                {active && (
                  <div className="flex flex-col gap-1.5">
                    {meta.ficha_fields.map((f) => (
                      <div key={f.key} className="flex flex-col gap-0.5">
                        <div className="flex items-center justify-between">
                          <Label className="text-[11px]">
                            {f.label}
                            {changed(f.key) && <span className="ml-1.5 font-normal text-accent">modificado</span>}
                          </Label>
                          <Counter value={ficha[f.key] || ""} max={limits.ficha_field_chars} />
                        </div>
                        <Textarea
                          className="min-h-[58px] py-1.5 text-[12px]"
                          value={ficha[f.key] || ""}
                          onChange={(e) => setFicha(role.id, f.key, e.target.value)}
                          onBlur={(e) => !e.target.value.trim() && setFicha(role.id, f.key, role.ficha_default[f.key])}
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </Block>
      )}

      {customizing && step === "pipeline" && (
        <Block
          title="Roles extra del equipo"
          hint="Sumá hasta 4 roles a la cadena: un productor entrega su propio documento (ej. UX Designer después del Product Owner); un gate revisa y, si bloquea, devuelve la cadena a un rol anterior (ej. Compliance después del Developer)."
        >
          <CustomRolesCard
            value={draft.pipeline}
            onChange={(pipeline) => edit({ pipeline })}
            activeRoles={draft.activeRoles}
            limits={meta.pipeline_limits}
          />
        </Block>
      )}

      {customizing && step === "skills" && (
        <SkillsCard
          stackId={stackChoice}
          profiles={profiles}
          roles={meta.roles}
          value={draft.skills}
          onChange={(skills) => edit({ skills })}
          limits={limits.skills || SKILL_LIMITS}
          canPickStack={canPickStack}
          onStackChange={(stack) => edit({ stack })}
        />
      )}

      {customizing && step === "guardrails" && (
      <Block
        title="Guardrails de entrada y de salida"
        hint="SI el patrón aparece ENTONCES la plataforma actúa, sin preguntarle al LLM. Entrada = el requerimiento; salida = cada archivo que genera un agente. Se suman a los guardrails que ya trae la plataforma."
      >
        <div className="flex flex-col gap-2">
          <div className="rounded-md border border-border bg-panel-2 p-2.5 text-[11.5px] text-muted-foreground">
            <div className="mb-1 font-semibold text-foreground">Ya incluidos (siempre activos)</div>
            {meta.builtin_guardrails.map((g, i) => (
              <div key={i}>
                <span className="font-semibold text-accent">SI</span> {g.si}{" "}
                <span className="font-semibold text-accent">ENTONCES</span> {g.entonces}.
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12.5px] font-semibold text-foreground">Guardrails propios del equipo ({draft.guardrails.length})</span>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => addRule({ nombre: "", etapa: "entrada", tipo: "regex", patron: "", accion: "bloquea" })}
            >
              <Plus className="size-3.5" /> Agregar guardrail
            </Button>
          </div>
          {draft.guardrails.length === 0 && (
            <div className="rounded-md border border-dashed border-border p-3 text-[11.5px] text-muted-foreground">
              Todavía no hay guardrails propios. Pulsa “Agregar guardrail” o parte de uno de los ejemplos de abajo.
            </div>
          )}
          {draft.guardrails.map((rule, i) => (
            <div key={i} className="rounded-md border border-accent bg-panel p-3 text-[12px]">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="font-semibold text-foreground">{rule.nombre.trim() || `Guardrail ${i + 1}`}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  title="Quitar este guardrail"
                  onClick={() => edit({ guardrails: draft.guardrails.filter((_, j) => j !== i) })}
                >
                  <Trash2 className="size-3.5" /> Quitar
                </Button>
              </div>
              <div className="grid gap-2 md:grid-cols-2">
                <div className="flex flex-col gap-1">
                  <Label className="text-[11px]">Nombre</Label>
                  <Input placeholder="Ej: numero-de-tarjeta" value={rule.nombre} onChange={(e) => setRule(i, { nombre: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1">
                  <Label className="text-[11px]">¿Dónde se revisa?</Label>
                  <select className={selectClass} value={rule.etapa} onChange={(e) => setRule(i, { etapa: e.target.value })}>
                    <option value="entrada">En la entrada (lo que escribe la persona)</option>
                    <option value="salida">En la salida (lo que generan los agentes)</option>
                  </select>
                </div>
                <div className="flex flex-col gap-1">
                  <Label className="text-[11px]">¿Qué buscar?</Label>
                  <div className="flex gap-1.5">
                    <select className={selectClass} value={rule.tipo} onChange={(e) => setRule(i, { tipo: e.target.value })}>
                      <option value="regex">Una regex</option>
                      <option value="palabras">Palabras</option>
                    </select>
                    <Input
                      className="flex-1 font-mono text-[12px]"
                      placeholder={rule.tipo === "palabras" ? "sueldo, salario" : "\\b\\d{16}\\b"}
                      value={rule.patron}
                      onChange={(e) => setRule(i, { patron: e.target.value })}
                    />
                  </div>
                </div>
                <div className="flex flex-col gap-1">
                  <Label className="text-[11px]">Si lo encuentra…</Label>
                  <select className={selectClass} value={rule.accion} onChange={(e) => setRule(i, { accion: e.target.value })}>
                    {Object.entries(ACTION_HELP).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="mt-2 text-[11px] text-muted-foreground">
                <span className="font-semibold text-accent">SI</span> {rule.tipo === "palabras" ? "alguna de las palabras" : "la regex"} aparece en la{" "}
                {rule.etapa} <span className="font-semibold text-accent">ENTONCES</span> {ACTION_LABEL[rule.accion] || rule.accion}.
              </div>
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            Ejemplos para partir de uno:
            {RULE_PRESETS.map((p) => (
              <button
                key={p.nombre}
                type="button"
                className="rounded-full border border-border bg-panel-2 px-2 py-0.5 hover:border-accent hover:text-accent"
                onClick={() => addRule(p)}
              >
                {p.nombre}
              </button>
            ))}
          </div>

          <div className="mt-2 rounded-md border border-dashed border-border p-2.5">
            <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-semibold text-foreground">
              <FlaskConical className="size-3.5 text-accent" /> Probar sin correr nada
            </div>
            <div className="flex flex-wrap items-start gap-1.5">
              <Textarea
                className="min-h-[44px] min-w-[240px] flex-1 py-1.5 text-[12px]"
                placeholder="Pega un texto de ejemplo (no uses datos reales)…"
                value={testText}
                onChange={(e) => setTestText(e.target.value)}
              />
              <select className={selectClass} value={testEtapa} onChange={(e) => setTestEtapa(e.target.value)}>
                <option value="entrada">como entrada</option>
                <option value="salida">como salida</option>
              </select>
              <Button size="sm" className="h-9" onClick={handleTestRules} disabled={!testText.trim() || !draft.guardrails.length}>
                Probar
              </Button>
            </div>
            {testResult && (
              <div className="mt-1.5 text-[12px]">
                {testResult.error ? (
                  <span className="text-err">{testResult.error}</span>
                ) : (
                  <>
                    Resultado:{" "}
                    <Badge variant={testResult.action === "block" ? "err" : testResult.action === "allow" ? "ok" : "warn"}>
                      {RESULT_LABEL[testResult.action] || testResult.action}
                    </Badge>
                    {testResult.findings.map((f, i) => (
                      <div key={i} className="mt-1 text-muted-foreground">
                        <span className="font-mono text-[11px]">{f.rule}</span> · {f.detail}
                      </div>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </Block>
      )}

      {customizing && step === "attempts" && (
      <Block
        title="Intentos"
        hint="Cuántas veces insiste el equipo de agentes antes de frenar. Más intentos = más calidad posible, pero también más tiempo y más tokens."
      >
        <div className="flex flex-col gap-3 text-[12.5px]">
          <label className="flex flex-wrap items-center gap-2">
            <span>Si el Review gate bloquea el pase, el Developer corrige y se revisa de nuevo hasta</span>
            <select
              className={selectClass}
              value={draft.loop.max_review_cycles}
              onChange={(e) => setLoop({ max_review_cycles: Number(e.target.value) })}
            >
              {[1, 2, 3].map((n) => (
                <option key={n} value={n}>
                  {n} {n === 1 ? "vez" : "veces"}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-wrap items-center gap-2">
            <span>Si un agente entrega algo inválido (formato, tests), se le pide de nuevo hasta</span>
            <select
              className={selectClass}
              value={draft.loop.max_validation_retries}
              onChange={(e) => setLoop({ max_validation_retries: Number(e.target.value) })}
            >
              {[0, 1, 2].map((n) => (
                <option key={n} value={n}>
                  {n} {n === 1 ? "vez" : "veces"}
                </option>
              ))}
            </select>
            <span>y después la corrida falla.</span>
          </label>
          <label className="flex flex-wrap items-center gap-2">
            <span>Marcar en rojo en el visor de contexto una fase que use más de</span>
            <select
              className={selectClass}
              value={draft.loop.context_budget ?? ""}
              onChange={(e) => setLoop({ context_budget: e.target.value ? Number(e.target.value) : null })}
            >
              {BUDGET_OPTIONS.map((n) => (
                <option key={n ?? "auto"} value={n ?? ""}>
                  {fmtBudget(n)}
                </option>
              ))}
            </select>
          </label>
        </div>
      </Block>
      )}

      {customizing && step === "human" && (
      <Block
        title="Aprobaciones humanas"
        hint="En qué momentos la corrida se detiene a esperar a una persona."
      >
        <div className="flex flex-col gap-3 text-[12.5px]">
          <label className="flex flex-col gap-1">
            <span className="font-semibold text-foreground">Cuando el Review gate agota sus intentos sin aprobar</span>
            <select
              className={cn(selectClass, "max-w-[560px]")}
              value={draft.loop.human_on_block ? "ask" : "block"}
              onChange={(e) => setLoop({ human_on_block: e.target.value === "ask" })}
            >
              <option value="ask">Pide una decisión humana (reintentar, aceptar el riesgo o cortar)</option>
              <option value="block">Corta la corrida como bloqueada</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-semibold text-foreground">Cuando el Review gate aprueba</span>
            <select
              className={cn(selectClass, "max-w-[560px]")}
              value={draft.loop.require_approval ? "ask" : "go"}
              onChange={(e) => setLoop({ require_approval: e.target.value === "ask" })}
            >
              <option value="go">Sigue a Deploy sin preguntar</option>
              <option value="ask">Pide aprobación humana antes de Deploy</option>
            </select>
          </label>
          <p className="m-0 text-[11.5px] text-muted-foreground">
            Los guardrails con acción “pedir aprobación” (paso Guardrails) también detienen la corrida hasta que una persona decida.
          </p>
        </div>
      </Block>
      )}

      {(!customizing || step === "llm") && (
      <Block
        title={customizing ? "LLM del workspace" : "LLM del workspace (opcional)"}
        hint="Con tu propia API key tu grupo tiene su propio límite de uso y no compite con los demás. Sin esto, se usa el LLM del servidor."
      >
        <label className="mb-2 flex items-center gap-2 text-[12.5px]">
          <input type="checkbox" className="accent-accent" checked={draft.ownLlm} onChange={(e) => edit({ ownLlm: e.target.checked })} />
          Usar un LLM propio en este workspace
        </label>
        {draft.ownLlm && (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex flex-col gap-1">
                <Label className="text-[11.5px]">Proveedor</Label>
                <select className={selectClass} value={draft.llm.provider} onChange={(e) => setLlm({ provider: e.target.value })}>
                  {meta.providers.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex min-w-[200px] flex-1 flex-col gap-1">
                <Label className="text-[11.5px]">Modelo</Label>
                <Input placeholder="Ej: openai/gpt-oss-120b" value={draft.llm.model} onChange={(e) => setLlm({ model: e.target.value })} />
              </div>
              {!["ollama", "claude_code", "copilot"].includes(draft.llm.provider) && (
                <div className="flex min-w-[220px] flex-1 flex-col gap-1">
                  <Label className="text-[11.5px]">API key</Label>
                  <Input
                    type="password"
                    autoComplete="off"
                    placeholder={
                      savedLlm?.key_present && savedLlm.provider === draft.llm.provider
                        ? `guardada (termina en ${savedLlm.key_hint || "····"}) · escribe para reemplazarla`
                        : "pega la key de tu grupo"
                    }
                    value={draft.llm.api_key}
                    onChange={(e) => setLlm({ api_key: e.target.value })}
                  />
                </div>
              )}
              <Button variant="secondary" onClick={handleTestLlm} disabled={!draft.llm.model.trim() || llmTest?.pending}>
                <PlugZap className="size-3.5" /> {dirty ? "Guardar y probar" : "Probar conexión"}
              </Button>
            </div>
            <span className="text-[11px] text-muted-foreground">
              La key se guarda solo en el servidor del taller y no se vuelve a mostrar. Probar la conexión gasta unos pocos
              tokens.{draft.llm.provider === "ollama" && " Ollama usa el modelo local del equipo donde corre el servidor."}
              {draft.llm.provider === "claude_code" &&
                " Claude Code usa el plan de Claude del equipo donde corre el servidor (modelos: sonnet, opus, haiku)."}
              {draft.llm.provider === "copilot" &&
                " Copilot usa la sesión de GitHub Copilot del equipo donde corre el servidor (modelo: auto)."}
              {draft.llm.provider === "azure_foundry" &&
                " Foundry: el modelo es el nombre del despliegue. La key es opcional: sin ella se usa Entra ID (identidad administrada en Azure, az login en local)."}
            </span>
            {llmTest && !llmTest.pending && (
              <span className={cn("text-[12px]", llmTest.ok ? "text-ok" : "text-err")}>
                {llmTest.ok ? "Conexión correcta: " : "No funcionó: "}
                {llmTest.detail}
              </span>
            )}
          </div>
        )}
      </Block>
      )}

      {(!customizing || step === "llm") && (
        <Block
          title="Perfil en el Cerebro CIX (opcional)"
          hint="Qué laboratorio del cerebro ve este workspace al elegir una Solución como requerimiento (ej. p2p, ahorro). Vacío = el perfil global de Integraciones."
        >
          <Input
            className="max-w-[240px]"
            placeholder="ej. p2p"
            value={draft.cerebroPerfil}
            onChange={(e) => edit({ cerebroPerfil: e.target.value })}
          />
        </Block>
      )}

      {customizing && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="secondary" disabled={stepIndex <= 0} onClick={() => setStep(steps[stepIndex - 1].id)}>
            <ChevronLeft className="size-3.5" /> Anterior
          </Button>
          <span className="text-[11.5px] text-muted-foreground">
            Paso {stepIndex + 1} de {steps.length} · {steps[stepIndex].label}
            {stepIndex === steps.length - 1 && " · último paso: guarda el workspace"}
          </span>
          <Button variant="secondary" disabled={stepIndex >= steps.length - 1} onClick={() => setStep(steps[stepIndex + 1].id)}>
            Siguiente <ChevronRight className="size-3.5" />
          </Button>
        </div>
      )}

      <div className="sticky bottom-0 flex flex-wrap items-center gap-3 rounded-xl border border-border bg-panel px-4 py-3">
        <span className={cn("min-w-0 flex-1 text-[12px]", message ? (message.ok ? "text-ok" : "text-err") : "text-muted-foreground")}>
          {message ? message.text : dirty ? "Hay cambios sin guardar." : `Workspace “${project.name}” sin cambios pendientes.`}
        </span>
        {customizing && (
          <Button variant="ghost" onClick={handleReset} disabled={saving}>
            <RotateCcw className="size-3.5" /> Volver a la preestablecida
          </Button>
        )}
        <Button variant="cta" onClick={handleSave} disabled={!dirty || saving}>
          <Save className="size-3.5" /> Guardar workspace
        </Button>
      </div>
    </div>
  );
}
