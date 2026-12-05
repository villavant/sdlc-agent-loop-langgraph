const BASE = "/api";

// Instancia compartida (SHARED_MODE): si la cookie del código de acceso venció
// o falta, cualquier llamada responde 401 y App vuelve a pedir el código.
export const LOGIN_REQUIRED_EVENT = "sdlc:login-required";

function checkAuth(res) {
  if (res.status === 401) window.dispatchEvent(new Event(LOGIN_REQUIRED_EVENT));
  return res;
}

async function getJSON(path) {
  const res = checkAuth(await fetch(`${BASE}${path}`));
  return res.json();
}

async function sendJSON(method, path, body) {
  const res = checkAuth(
    await fetch(`${BASE}${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  );
  return { ok: res.ok, data: await res.json() };
}

export const getAccess = () => getJSON("/access");
export const login = (code) => sendJSON("POST", "/login", { code });

export const getConfig = () => getJSON("/config");
export const getConstitution = (id) => getJSON(`/constitution${id ? `?constitution_id=${encodeURIComponent(id)}` : ""}`);
export const getConstitutions = () => getJSON("/constitutions");
export const getGraph = () => getJSON("/graph");
export const getRuns = (projectId) => getJSON(`/runs${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);
export const getRunEvents = (id) => getJSON(`/runs/${id}/events`);
// Si una corrida fallida se puede continuar, y desde qué fase.
export const getRunResume = (id) => getJSON(`/runs/${encodeURIComponent(id)}/resume`);
export const continueRun = (id, extraAttempts) =>
  sendJSON("POST", `/runs/${encodeURIComponent(id)}/continue`, { extra_attempts: extraAttempts });
export const getRunPreview = (id) => getJSON(`/runs/${id}/preview`);
export const runPreviewTests = (id) => sendJSON("POST", `/runs/${id}/preview/tests`);
export const previewPageUrl = (id) => `${BASE}/runs/${id}/preview/page`;
export const getDictionary = (projectId) =>
  getJSON(`/knowledge/dictionary${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);
export const getKnowledgeGraph = (projectId) =>
  getJSON(`/knowledge/graph${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);
export const getKnowledgePage = (id) => getJSON(`/knowledge/page/${encodeURIComponent(id)}`);

export const getProjects = () => getJSON("/projects");
export const getRoles = () => getJSON("/roles");
const projectQuery = (projectId) => (projectId ? `?project_id=${encodeURIComponent(projectId)}` : "");
// Corrida en curso del workspace (o del "sin workspace"): { active: { mode, run_id } | null }
export const getActiveRun = (projectId) => getJSON(`/runs/active${projectQuery(projectId)}`);

// `config`: cambio parcial de la configuración del workspace (Constitution,
// fichas de rol, loop, guardrails, LLM). `activeRoles` es opcional.
export const saveWorkspace = (id, { activeRoles, config }) =>
  sendJSON("PUT", `/projects/${encodeURIComponent(id)}`, {
    ...(activeRoles ? { active_roles: activeRoles } : {}),
    config,
  });
export const duplicateWorkspace = (id, name) =>
  sendJSON("POST", `/projects/${encodeURIComponent(id)}/duplicate`, { name });
export const testWorkspaceLlm = (id) => sendJSON("POST", `/projects/${encodeURIComponent(id)}/llm/test`);
export const testGuardrails = (rules, text, etapa) => sendJSON("POST", "/guardrails/test", { rules, text, etapa });
export const getLlmConfig = () => getJSON("/llm-config");

export async function createProject(name, activeRoles) {
  const res = await fetch(`${BASE}/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, active_roles: activeRoles }),
  });
  return { ok: res.ok, data: await res.json() };
}

export async function updateProject(id, activeRoles) {
  const res = await fetch(`${BASE}/projects/${encodeURIComponent(id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ active_roles: activeRoles }),
  });
  return { ok: res.ok, data: await res.json() };
}

export async function setLlmConfig(roleId, provider, model) {
  const res = await fetch(`${BASE}/llm-config/${encodeURIComponent(roleId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider, model }),
  });
  return { ok: res.ok, data: await res.json() };
}

export const getIntegrations = () => getJSON("/integrations");

// `values`: { VARIABLE: valor | null } — null vuelve al valor de .env.
export async function saveIntegrations(values) {
  const res = await fetch(`${BASE}/integrations`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
  return { ok: res.ok, data: await res.json() };
}

// Soluciones del Cerebro CIX que el perfil (global o del workspace) puede usar como requerimiento.
export const getCerebroSolutions = (projectId) =>
  getJSON(`/cerebro/solutions${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);

export async function testIntegration(sectionId) {
  const res = await fetch(`${BASE}/integrations/${encodeURIComponent(sectionId)}/test`, { method: "POST" });
  return { ok: res.ok, data: await res.json() };
}

// Decisión humana cuando el Review gate bloqueó sin converger.
// `action`: "retry" (text = indicación) | "override" (text = justificación) | "abort".
export async function intervene(runId, action, text = "") {
  const res = await fetch(`${BASE}/runs/${encodeURIComponent(runId)}/intervention`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, text }),
  });
  return { ok: res.ok, data: await res.json() };
}

export async function approveDeploy(runId, approved) {
  const res = await fetch(`${BASE}/runs/${encodeURIComponent(runId)}/approval`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  return { ok: res.ok, data: await res.json() };
}

export async function startRun(body) {
  const res = await fetch(`${BASE}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  return { ok: res.ok, data };
}

// Igual que el connectEvents() de dashboard.html: EventSource nativo, se
// reconecta solo si se corta. Devuelve un cleanup para cerrar la conexión.
// El stream es por workspace: cada grupo recibe solo los eventos de sus corridas.
export function subscribeEvents(projectId, onEvent) {
  const source = new EventSource(`${BASE}/events${projectQuery(projectId)}`);
  source.onmessage = (e) => {
    try {
      onEvent(JSON.parse(e.data));
    } catch (err) {
      console.error("evento invalido", err);
    }
  };
  return () => source.close();
}
