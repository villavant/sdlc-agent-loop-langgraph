import { useEffect, useState } from "react";
import { CheckCircle2, Lock, XCircle } from "lucide-react";
import { getIntegrations, saveIntegrations, testIntegration } from "../api";
import { Card, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

const SOURCE_LABEL = { dashboard: "guardado acá", env: ".env", default: "default" };
const TESTABLE = new Set(["github", "jira", "confluence", "cerebro"]);
const isOn = (v) => !["off", "0", "false", "no"].includes(String(v).trim().toLowerCase());

function Toggle({ checked, onChange, label }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-foreground">
      <input type="checkbox" className="size-3.5 accent-current" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

function Section({ section, onSaved, bare = false }) {
  const initial = Object.fromEntries(section.fields.map((f) => [f.key, f.value]));
  const [values, setValues] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [test, setTest] = useState(null);

  // si el servidor devuelve valores nuevos (tras guardar), se reflejan en el form
  useEffect(() => setValues(Object.fromEntries(section.fields.map((f) => [f.key, f.value]))), [section]);

  const changed = section.fields.filter((f) => String(values[f.key]) !== String(f.value));
  const hasOverrides = section.fields.some((f) => f.source === "dashboard");
  const set = (key, value) => setValues((v) => ({ ...v, [key]: value }));

  async function save(payload) {
    setBusy(true);
    setError(null);
    setTest(null);
    const { ok, data } = await saveIntegrations(payload);
    setBusy(false);
    if (ok) onSaved(data);
    else setError(data.error || "no se pudo guardar");
  }

  async function runTest() {
    setBusy(true);
    setTest(null);
    const { data } = await testIntegration(section.id);
    setBusy(false);
    setTest(data);
  }

  return (
    <div className="border-t border-border py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2">
        {!bare && <span className="text-[13px] font-semibold text-foreground">{section.title}</span>}
        {section.id === "human" && (
          <span className="text-[11.5px] text-muted-foreground">Pausas activas: {section.reasons.join(" · ")}</span>
        )}
        {section.id === "llm" && (
          <span className="text-[11.5px] text-muted-foreground">Ahora: {section.reasons.join(" · ")}</span>
        )}
        {!["atlassian", "human", "llm"].includes(section.id) && (
          <Badge variant={section.active ? "ok" : "default"}>{section.active ? "activo" : "inactivo"}</Badge>
        )}
        {section.id === "atlassian" && (
          <Badge variant={section.active ? "ok" : "warn"}>{section.active ? "cuenta completa" : "cuenta incompleta"}</Badge>
        )}
        {section.id !== "llm" && !section.active && section.reasons.length > 0 && (
          <span className="text-[11.5px] text-muted-foreground">{section.reasons.join(" · ")}</span>
        )}
      </div>
      {!bare && <div className="mt-0.5 text-[11.5px] text-muted-foreground">{section.description}</div>}

      <div className="mt-2.5 grid gap-2">
        {section.fields.map((f) =>
          f.type === "bool" ? (
            <div key={f.key} className="flex items-center gap-2">
              <Toggle checked={isOn(values[f.key])} onChange={(v) => set(f.key, v ? "true" : "false")} label={f.label} />
              <span className="text-[10.5px] text-muted-foreground">({SOURCE_LABEL[f.source]})</span>
            </div>
          ) : (
            <div key={f.key} className="grid gap-1 sm:grid-cols-[200px_1fr] sm:items-center">
              <span className="text-[12px] text-foreground">
                {f.label} <span className="text-[10.5px] text-muted-foreground">({SOURCE_LABEL[f.source]})</span>
              </span>
              <Input
                value={values[f.key] ?? ""}
                placeholder={f.help || f.key}
                title={f.help || f.key}
                onChange={(e) => set(f.key, e.target.value)}
              />
            </div>
          )
        )}
        {section.secrets.map((s) => (
          <div key={s.key} className="flex flex-wrap items-center gap-2 text-[12px]" title={s.help}>
            <Lock className="size-3.5 text-muted-foreground" />
            <span className="text-foreground">{s.label}</span>
            {s.configured ? (
              <Badge variant="ok">configurado en .env</Badge>
            ) : (
              <Badge variant="err">falta {s.key} en .env</Badge>
            )}
            {s.help && <span className="text-[10.5px] text-muted-foreground">{s.help}</span>}
          </div>
        ))}
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          disabled={busy || changed.length === 0}
          onClick={() => save(Object.fromEntries(changed.map((f) => [f.key, values[f.key]])))}
        >
          Guardar
        </Button>
        {hasOverrides && (
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            title="Borra lo guardado acá y vuelve a los valores de .env"
            onClick={() =>
              save(Object.fromEntries(section.fields.filter((f) => f.source === "dashboard").map((f) => [f.key, null])))
            }
          >
            Volver a .env
          </Button>
        )}
        {TESTABLE.has(section.id) && (
          <Button size="sm" variant="secondary" disabled={busy || changed.length > 0} onClick={runTest}
            title={changed.length > 0 ? "Guardá los cambios antes de probar" : "Verifica credenciales y permisos sin crear nada"}>
            Probar conexión
          </Button>
        )}
        {error && <span className="text-[11.5px] text-err">{error}</span>}
      </div>

      {test && (
        <ul className="mt-2 grid gap-1">
          {test.error && <li className="text-[11.5px] text-err">{test.error}</li>}
          {(test.checks || []).map((c) => (
            <li key={c.label} className="flex items-start gap-1.5 text-[11.5px]">
              {c.ok ? (
                <CheckCircle2 className="mt-px size-3.5 shrink-0 text-ok" />
              ) : (
                <XCircle className="mt-px size-3.5 shrink-0 text-err" />
              )}
              <span className="text-foreground">{c.label}:</span>
              <span className={c.ok ? "text-muted-foreground" : "text-err"}>{c.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function IntegrationsConfig({
  only,
  exclude = [],
  title = "Integraciones (GitHub, Jira, Confluence)",
  intro,
}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    getIntegrations()
      .then(setData)
      .catch(() => setError("no se pudo leer la configuración de integraciones"));
  }, []);

  return (
    <Card>
      <CardTitle>{title}</CardTitle>
      <div className="text-[11.5px] text-muted-foreground">
        {intro || (
          <>
            Lo que se guarda acá gana sobre <code>.env</code> y aplica desde la próxima corrida, sin reiniciar. Los
            tokens solo se leen de <code>.env</code>: acá solo se ve si están configurados.
          </>
        )}
      </div>
      {error && <div className="mt-2 text-[12px] text-err">{error}</div>}
      {data?.sections && (
        <div className="mt-2">
          {data.sections
            .filter((s) => (only ? only.includes(s.id) : !exclude.includes(s.id)))
            .map((s) => (
              <Section key={s.id} section={s} onSaved={setData} bare={only?.length === 1} />
            ))}
        </div>
      )}
    </Card>
  );
}
