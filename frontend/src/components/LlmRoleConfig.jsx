import { useEffect, useState } from "react";
import { getLlmConfig, setLlmConfig } from "../api";
import { Card, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

const SOURCE_LABEL = { override: "override guardado", env: "variable de entorno", default: "default global" };

function Row({ role, providers, onSaved }) {
  const [provider, setProvider] = useState(role.provider);
  const [model, setModel] = useState(role.model);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function save() {
    setBusy(true);
    setError(null);
    const { ok, data } = await setLlmConfig(role.role_id, provider, model);
    setBusy(false);
    if (ok) onSaved();
    else setError(data.error || "no se pudo guardar");
  }

  async function reset() {
    setBusy(true);
    setError(null);
    const { ok, data } = await setLlmConfig(role.role_id, null, null);
    setBusy(false);
    if (ok) onSaved();
    else setError(data.error || "no se pudo resetear");
  }

  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-border py-2.5 first:border-t-0">
      <span className="w-[150px] shrink-0 text-[13px] font-medium text-foreground">{role.name}</span>
      <Select value={provider} onValueChange={setProvider}>
        <SelectTrigger className="w-[150px]">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {providers.map((p) => (
            <SelectItem key={p} value={p}>{p}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Input className="w-[220px]" value={model} onChange={(e) => setModel(e.target.value)} placeholder="nombre del modelo" />
      <Button size="sm" onClick={save} disabled={busy}>Guardar</Button>
      {role.source === "override" && (
        <Button size="sm" variant="secondary" onClick={reset} disabled={busy}>Restablecer</Button>
      )}
      <Badge variant={role.source === "override" ? "ok" : "default"}>{SOURCE_LABEL[role.source] || role.source}</Badge>
      {!role.key_present && <Badge variant="err">falta API key de "{role.provider}"</Badge>}
      {error && <span className="text-[11.5px] text-err">{error}</span>}
    </div>
  );
}

export default function LlmRoleConfig() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  function refresh() {
    getLlmConfig()
      .then(setData)
      .catch(() => setError("no disponible (¿modo replay sin LangChain instalado?)"));
  }

  useEffect(refresh, []);

  return (
    <Card>
      <CardTitle>Modelo por rol (mix de proveedores)</CardTitle>
      <div className="text-[11.5px] text-muted-foreground">
        Por defecto los 6 roles usan el mismo LLM global. Acá se puede asignar un proveedor/modelo distinto por
        rol — por ejemplo un modelo más potente para Architect y uno más barato para Developer. Solo afecta
        corridas en modo Live.
      </div>
      {error && <div className="mt-2 text-[12px] text-err">{error}</div>}
      {data?.error && <div className="mt-2 text-[12px] text-err">{data.error}</div>}
      {data?.roles && (
        <div className="mt-2">
          {data.roles.map((role) => (
            <Row key={role.role_id} role={role} providers={data.providers} onSaved={refresh} />
          ))}
        </div>
      )}
    </Card>
  );
}
