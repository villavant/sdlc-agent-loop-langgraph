import { ArrowDown, ArrowUp, Plus, ShieldCheck, Trash2, Undo2, Puzzle } from "lucide-react";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { cn } from "../lib/utils";

// Roles personalizados del workspace (pipeline.py): se intercalan en la cadena
// de los 6 roles fijos. Un "productor" entrega un documento propio; un "gate"
// además puede bloquear y devolver la cadena a un rol anterior.

export const BUILTIN = [
  { id: "specify", role: "product_owner", name: "Product Owner" },
  { id: "plan", role: "architect", name: "Arquitecto/a" },
  { id: "tasks", role: "tech_lead", name: "Tech Lead" },
  { id: "implement", role: "developer", name: "Developer" },
  { id: "review", role: "qa_security", name: "QA & Seguridad" },
  { id: "deploy", role: "devops", name: "DevOps" },
];
const FALLBACK_LIMITS = { max_roles: 4, nombre_chars: 40, instrucciones_chars: 1500, ciclos: [1, 3] };
const selectClass =
  "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent";

const slug = (text) =>
  text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .replace(/^(\d)/, "r_$1")
    .slice(0, 30);

const newRole = (n) => ({
  id: "",
  nombre: "",
  tipo: "productor",
  despues_de: "specify",
  recibe: ["*"],
  entrega: "",
  instrucciones: "",
  si_bloquea_vuelve_a: "implement",
  max_ciclos: 2,
  ficha: {},
  _key: `nuevo-${Date.now()}-${n}`,
});

// Mismo orden que pipeline.order() en el servidor.
export function pipelineOrder(customs, activeIds) {
  const active = BUILTIN.filter((b) => activeIds.includes(b.role)).map((b) => b.id);
  const customIds = new Set(customs.map((c) => c.id));
  const anchor = (c) => {
    if (customIds.has(c.despues_de) || active.includes(c.despues_de)) return c.despues_de;
    const idx = BUILTIN.findIndex((b) => b.id === c.despues_de);
    const prev = BUILTIN.slice(0, idx).map((b) => b.id).filter((id) => active.includes(id));
    return prev[prev.length - 1] || active[0];
  };
  const out = [];
  const place = (after) =>
    customs.forEach((c) => {
      if (c.id && anchor(c) === after && !out.includes(c.id)) {
        out.push(c.id);
        place(c.id);
      }
    });
  active.forEach((id) => {
    out.push(id);
    if (id !== "deploy") place(id);
  });
  return out;
}

export default function CustomRolesCard({ value, onChange, activeRoles, limits }) {
  const lim = { ...FALLBACK_LIMITS, ...(limits || {}) };
  const roles = value || [];
  const nameOf = (id) => BUILTIN.find((b) => b.id === id)?.name || roles.find((r) => r.id === id)?.nombre || id;
  const order = pipelineOrder(roles, activeRoles);

  const update = (i, patch) => onChange(roles.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const move = (i, delta) => {
    const next = roles.slice();
    [next[i], next[i + delta]] = [next[i + delta], next[i]];
    onChange(next);
  };
  const remove = (i) => onChange(roles.filter((_, j) => j !== i));
  const add = () => onChange([...roles, newRole(roles.length)]);

  return (
    <div className="grid gap-3">
      {/* La cadena resultante: así va a correr el pipeline */}
      <div className="rounded-md border border-border bg-panel-2 p-2.5">
        <div className="mb-1.5 text-[11.5px] font-semibold text-foreground">Así corre el pipeline</div>
        <ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0 text-[11.5px]">
          {order.map((id, i) => {
            const custom = roles.find((r) => r.id === id);
            return (
              <li key={id} className="flex items-center gap-1">
                {i > 0 && <span className="text-muted-foreground">→</span>}
                <span
                  className={cn(
                    "rounded-full border px-2 py-0.5",
                    custom ? "border-dashed border-[var(--color-phase-custom)] text-[var(--color-phase-custom)]" : "border-border text-foreground"
                  )}
                  title={custom?.tipo === "gate" ? `Gate: si bloquea vuelve a ${nameOf(custom.si_bloquea_vuelve_a)}` : undefined}
                >
                  {custom?.tipo === "gate" && "🛂 "}
                  {nameOf(id)}
                </span>
              </li>
            );
          })}
        </ol>
        <p className="m-0 mt-1.5 text-[10.5px] text-muted-foreground">
          QA & Seguridad sigue siendo el Review gate obligatorio: si bloquea, vuelve a Developer.
        </p>
      </div>

      {roles.map((r, i) => {
        const before = order.slice(0, Math.max(order.indexOf(r.id), 0)).filter((id) => id !== "deploy");
        const anchors = [
          ...BUILTIN.filter((b) => b.id !== "deploy").map((b) => ({ id: b.id, label: `${b.name}${activeRoles.includes(b.role) ? "" : " (no está en el equipo)"}` })),
          ...roles.slice(0, i).filter((o) => o.id).map((o) => ({ id: o.id, label: o.nombre || o.id })),
        ];
        return (
          <div key={r._key || r.id || i} className="rounded-lg border border-dashed border-[var(--color-phase-custom)] bg-panel p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              {r.tipo === "gate" ? <ShieldCheck className="size-4 text-[var(--color-phase-custom)]" /> : <Puzzle className="size-4 text-[var(--color-phase-custom)]" />}
              <span className="text-[13px] font-semibold text-foreground">{r.nombre || "Rol nuevo"}</span>
              <Badge variant="default">{r.tipo === "gate" ? "gate" : "productor"}</Badge>
              <span className="flex-1" />
              <Button size="sm" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} title="Subir en la lista">
                <ArrowUp className="size-3.5" />
              </Button>
              <Button size="sm" variant="ghost" disabled={i === roles.length - 1} onClick={() => move(i, 1)} title="Bajar en la lista">
                <ArrowDown className="size-3.5" />
              </Button>
              <Button size="sm" variant="ghost" onClick={() => remove(i)} title="Quitar este rol">
                <Trash2 className="size-3.5" />
              </Button>
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <div className="flex flex-col gap-1">
                <Label className="text-[11.5px]">Nombre</Label>
                <Input
                  value={r.nombre}
                  maxLength={lim.nombre_chars}
                  placeholder="Ej: UX Designer"
                  onChange={(e) => {
                    const nombre = e.target.value;
                    // el id sigue al nombre mientras el rol es nuevo
                    update(i, r._key ? { nombre, id: slug(nombre) } : { nombre });
                  }}
                />
              </div>
              <div className="flex flex-col gap-1">
                <Label className="text-[11.5px]">Tipo</Label>
                <select className={selectClass} value={r.tipo} onChange={(e) => update(i, { tipo: e.target.value })}>
                  <option value="productor">Productor: entrega un documento y sigue</option>
                  <option value="gate">Gate: revisa y puede bloquear el pase</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <Label className="text-[11.5px]">Corre después de</Label>
                <select className={selectClass} value={r.despues_de} onChange={(e) => update(i, { despues_de: e.target.value })}>
                  {anchors.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <Label className="text-[11.5px]">Entrega (archivo)</Label>
                <Input
                  value={r.entrega}
                  placeholder="Ej: UX.md"
                  onChange={(e) => update(i, { entrega: e.target.value.trim() })}
                />
              </div>
              <div className="flex flex-col gap-1 sm:col-span-2">
                <Label className="text-[11.5px]">Recibe</Label>
                <Input
                  value={(r.recibe || ["*"]).join(", ")}
                  placeholder="* (todo) o archivos separados por coma: REQUIREMENTS.md, UX.md"
                  onChange={(e) =>
                    update(i, { recibe: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })
                  }
                />
                <span className="text-[10.5px] text-muted-foreground">
                  * = todos los artefactos anteriores. Lo que entrega este rol llega a todas las fases siguientes.
                </span>
              </div>
              {r.tipo === "gate" && (
                <>
                  <div className="flex flex-col gap-1">
                    <Label className="text-[11.5px]">Si bloquea, vuelve a</Label>
                    <select
                      className={selectClass}
                      value={r.si_bloquea_vuelve_a}
                      onChange={(e) => update(i, { si_bloquea_vuelve_a: e.target.value })}
                    >
                      {before.map((id) => (
                        <option key={id} value={id}>
                          {nameOf(id)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <Label className="text-[11.5px]">Bloqueos antes de cortar la corrida</Label>
                    <select
                      className={selectClass}
                      value={r.max_ciclos}
                      onChange={(e) => update(i, { max_ciclos: Number(e.target.value) })}
                    >
                      {Array.from({ length: lim.ciclos[1] - lim.ciclos[0] + 1 }, (_, k) => lim.ciclos[0] + k).map((n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              )}
              <div className="flex flex-col gap-1 sm:col-span-2">
                <div className="flex items-center justify-between">
                  <Label className="text-[11.5px]">Instrucciones para el agente</Label>
                  <span className={cn("text-[10.5px]", (r.instrucciones || "").length > lim.instrucciones_chars ? "text-err" : "text-muted-foreground")}>
                    {(r.instrucciones || "").length} / {lim.instrucciones_chars}
                  </span>
                </div>
                <Textarea
                  className="min-h-[70px]"
                  value={r.instrucciones || ""}
                  placeholder={
                    r.tipo === "gate"
                      ? "Qué revisa y cuándo bloquea. Ej: bloquea si falta el aviso legal en pantallas con datos personales."
                      : "Qué produce y con qué formato. Ej: flujo de pantallas, estados vacíos y textos clave."
                  }
                  onChange={(e) => update(i, { instrucciones: e.target.value })}
                />
              </div>
            </div>
          </div>
        );
      })}

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" onClick={add} disabled={roles.length >= lim.max_roles}>
          <Plus className="size-3.5" /> Agregar rol
        </Button>
        <span className="text-[11px] text-muted-foreground">
          {roles.length} de {lim.max_roles}. Usan el LLM del workspace (o el del servidor).
        </span>
        {roles.length > 0 && (
          <Button variant="ghost" size="sm" onClick={() => onChange([])}>
            <Undo2 className="size-3.5" /> Quitar todos
          </Button>
        )}
      </div>
    </div>
  );
}
