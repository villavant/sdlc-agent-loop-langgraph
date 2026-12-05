// Colores de los nodos en hex (three.js no entiende var(--css)).
// En vez de un color por tipo (11: "arbolito de navidad"), 3 grupos por lo que
// significan + grises para el contexto. Es un grafo disperso: la guía de
// dataviz valida como mucho 3 colores entre todos los pares (validador:
// --pairs all). El subtipo se lee en la etiqueta del nodo (RF, CA, CMP, T…).
export const GROUPS = {
  pide: { label: "Lo que se pide (requisitos, criterios)", color: "#2a78d6" },
  construye: { label: "Lo que se construye (componentes, ADR, tareas, tests)", color: "#1baf7a" },
  qa: { label: "Lo que encontró QA (hallazgos)", color: "#eb6834" },
  contexto: { label: "Contexto (corridas, conceptos, sistema, fuentes)", color: "#9aa4b5" },
};
export const GROUP_OF = {
  requisito: "pide",
  criterio: "pide",
  componente: "construye",
  decision: "construye",
  tarea: "construye",
  test: "construye",
  hallazgo: "qa",
  corrida: "contexto",
  concepto: "contexto",
  modulo: "contexto",
  fuente: "contexto",
};
export const COLOR_HEX = Object.fromEntries(Object.entries(GROUP_OF).map(([tipo, g]) => [tipo, GROUPS[g].color]));
// las corridas, un gris más oscuro: son el ancla de cada subgrafo
COLOR_HEX.corrida = "#5b687c";

export const TYPE_LABEL = {
  concepto: "Concepto",
  modulo: "Sistema",
  corrida: "Corrida",
  fuente: "Fuente",
  requisito: "Requisito",
  criterio: "Criterio",
  componente: "Componente",
  decision: "Decisión (ADR)",
  tarea: "Tarea",
  test: "Test",
  hallazgo: "Hallazgo de QA",
};

export const TYPE_ORDER = ["concepto", "modulo", "corrida", "fuente", "requisito", "criterio", "componente", "decision", "tarea", "test", "hallazgo"];

// Subconjunto que se dibuja: la corrida elegida (o todas si `run` es "") y, si se pide,
// conceptos y sistema. `hidden` oculta grupos; `onlyGaps` deja los nodos con hueco y sus vecinos.
export function subsetGraph(graph, run, showConcepts, { hidden, onlyGaps } = {}) {
  const isShared = (n) => n.tipo === "concepto" || n.tipo === "modulo";
  let nodes = graph.nodes.filter(
    (n) => (run && n.run === run) || (showConcepts && isShared(n)) || (!run && !isShared(n))
  );
  if (hidden?.size) nodes = nodes.filter((n) => !hidden.has(GROUP_OF[n.tipo]));
  let keep = new Set(nodes.map((n) => n.id));
  let edges = graph.edges.filter((e) => keep.has(e.source) && keep.has(e.target));
  if (onlyGaps) {
    const gapIds = new Set(nodes.filter((n) => n.gaps.length).map((n) => n.id));
    keep = new Set(gapIds);
    edges.forEach((e) => {
      if (gapIds.has(e.source)) keep.add(e.target);
      if (gapIds.has(e.target)) keep.add(e.source);
    });
    nodes = nodes.filter((n) => keep.has(n.id));
    edges = edges.filter((e) => keep.has(e.source) && keep.has(e.target));
  }
  const degree = {};
  edges.forEach((e) => {
    degree[e.source] = (degree[e.source] || 0) + 1;
    degree[e.target] = (degree[e.target] || 0) + 1;
  });
  return { nodes: nodes.map((n) => ({ ...n, degree: degree[n.id] || 0 })), edges };
}

export function hasWebGL() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}
