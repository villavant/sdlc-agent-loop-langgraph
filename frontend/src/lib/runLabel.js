// Etiquetas legibles de corrida. El `run_id` (fecha UTC + palabras del prompt + sufijo)
// sigue siendo la clave interna: carpetas, ramas de Git y etiquetas de Jira la usan.

// Número de corrida dentro de su workspace (1 = la primera), por orden de creación.
export function runOrdinals(runs) {
  const byProject = {};
  for (const r of runs) (byProject[r.project_id || ""] ||= []).push(r);
  const out = {};
  for (const list of Object.values(byProject)) {
    [...list]
      .sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)))
      .forEach((r, i) => {
        out[r.run_id] = i + 1;
      });
  }
  return out;
}

export function shortTitle(text, n = 80) {
  const t = String(text || "").replace(/\s+/g, " ").trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
}

// run_id = YYYYMMDD-HHMMSS-... en UTC.
export function runDateFromId(runId) {
  const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(runId || "");
  if (!m) return "";
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]));
  return d.toLocaleString("es-PE", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

// `run_id -> "pedido corto · fecha"` a partir de los nodos "corrida" del grafo.
export function graphRunLabels(graph) {
  return Object.fromEntries(
    graph.nodes
      .filter((n) => n.tipo === "corrida")
      .map((n) => [n.run, [shortTitle(n.titulo, 56), runDateFromId(n.run)].filter(Boolean).join(" · ")])
  );
}
