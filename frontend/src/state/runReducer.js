// Puerto 1:1 del handleEvent() de dashboard.html a un reducer puro: mismo
// switch, mismos textos, mismas transiciones — solo cambia la forma de
// aplicar el cambio (retornar estado nuevo en vez de mutar el DOM). Esto es
// lo que permite reusar el mismo reducer para el modo en vivo (useLiveRun,
// evento por evento vía SSE) y para ver una corrida pasada (RunDetail,
// events.reduce(runReducer, initialRunState) de una sola pasada).

export const PHASES = [
  { id: "specify", name: "Product Owner", sdd: "Specify" },
  { id: "plan", name: "Arquitecto/a", sdd: "Plan" },
  { id: "tasks", name: "Tech Lead", sdd: "Tasks" },
  { id: "implement", name: "Developer", sdd: "Implement" },
  { id: "review", name: "QA & Seguridad", sdd: "Review" },
  { id: "deploy", name: "DevOps", sdd: "Deploy" },
];
export const PHASE_NAME = Object.fromEntries(PHASES.map((p) => [p.id, p.name]));

// Roles personalizados del workspace (pipeline.py): llegan en `run_start.pipeline`
// y se registran acá para que el chat, el visor de contexto y la barra de
// progreso los nombren y coloreen igual que a los fijos.
const customPhases = {};
export function registerPhases(phases) {
  (phases || []).filter((p) => p.custom).forEach((p) => (customPhases[p.id] = p));
}
export const phaseName = (id) => PHASE_NAME[id] || customPhases[id]?.name || id;
export const phaseSdd = (id) => PHASES.find((p) => p.id === id)?.sdd || customPhases[id]?.sdd || "";
// Los personalizados comparten un color (--color-phase-custom) y se distinguen por nombre.
export const phaseColor = (id) => `var(--color-phase-${id}, var(--color-phase-custom))`;
export const phaseAvatar = (id) =>
  PHASE_AVATAR[id] || (customPhases[id] ? (customPhases[id].tipo === "gate" ? "🛂" : "🧩") : "🤖");
export const PHASE_AVATAR = {
  specify: "🧭",
  plan: "🏗️",
  tasks: "📋",
  implement: "💻",
  review: "🕵️",
  deploy: "🚀",
};

export const initialRunState = {
  steps: {},
  // fases de la corrida en orden (fijas + personalizadas), de run_start.pipeline
  phases: PHASES,
  chat: [],
  // Burbuja abierta (recibiendo tokens) por fase. Se cierra en cada
  // phase_start/retry/validation_failed: cada intento tiene su propia burbuja.
  bubbleIndexByPhase: {},
  // Última burbuja de cada fase (abierta o no): ahí se cuentan sus artefactos.
  lastBubbleByPhase: {},
  attemptsByPhase: {},
  artifacts: [],
  runId: null,
  loopStep: null,
  loopBanner: null,
  blockedBanner: null,
  status: "listo",
  running: false,
  typingPhase: null,
  // harness / guardrails / conocimiento
  guardrails: [],
  tools: [],
  usage: [],
  contextQuality: [],
  contextWindows: [],
  approval: null,
  intervention: null,
  kg: null,
  atlassian: null,
  github: null,
};

let idCounter = 0;
const nextId = () => `e${idCounter++}`;

// `level` ordena el chat para quien mira la demo: "phase" (divisor de fase),
// "key" (hitos de la historia) o "detail" (ruido técnico, oculto por defecto).
// Errores y entradas con links siempre cuentan como "key".
function addSystem(state, text, isError = false, links = null, level = "detail", phase = null) {
  const lvl = level === "detail" && (isError || links?.length) ? "key" : level;
  return {
    ...state,
    chat: [...state.chat, { id: nextId(), kind: "system", isError, text, links, level: lvl, phase }],
  };
}

function closeBubble(state, phase) {
  const idx = state.bubbleIndexByPhase[phase];
  if (idx === undefined) return state;
  const chat = state.chat.slice();
  chat[idx] = { ...chat[idx], streaming: false };
  const { [phase]: _closed, ...rest } = state.bubbleIndexByPhase;
  return { ...state, chat, bubbleIndexByPhase: rest };
}

function closeAllBubbles(state) {
  return Object.keys(state.bubbleIndexByPhase).reduce(closeBubble, state);
}

function setStep(state, phase, value) {
  return { ...state, steps: { ...state.steps, [phase]: value } };
}

function appendDelta(state, phase, text) {
  const idx = state.bubbleIndexByPhase[phase];
  if (idx === undefined) {
    const attempt = (state.attemptsByPhase[phase] || 0) + 1;
    const chat = [
      ...state.chat,
      { id: nextId(), kind: "bubble", phase, text, attempt, streaming: true, artifactCount: 0 },
    ];
    return {
      ...state,
      chat,
      bubbleIndexByPhase: { ...state.bubbleIndexByPhase, [phase]: chat.length - 1 },
      lastBubbleByPhase: { ...state.lastBubbleByPhase, [phase]: chat.length - 1 },
      attemptsByPhase: { ...state.attemptsByPhase, [phase]: attempt },
    };
  }
  const chat = state.chat.slice();
  chat[idx] = { ...chat[idx], text: chat[idx].text + text };
  return { ...state, chat };
}

export function runReducer(state, event) {
  const { type, phase, payload } = event;
  switch (type) {
    case "run_start": {
      const phases = payload.pipeline?.length ? payload.pipeline : PHASES;
      registerPhases(phases);
      let s = addSystem({ ...initialRunState, phases }, `Requerimiento: "${payload.requirement}"`, false, null, "key");
      s = addSystem(s, `Proveedor: ${payload.provider} · modelo: ${payload.model}`);
      const profileText = payload.constitution_label
        ? `Perfil: ${payload.constitution_label}${payload.include_deploy === false ? " · sin fase Deploy" : ""}`
        : null;
      if (profileText) s = addSystem(s, profileText);
      return { ...s, runId: event.run_id, status: "trabajando…", running: true };
    }
    case "run_resumed": {
      // Continúa una corrida fallida: las fases que ya entregaron su documento están hechas.
      const doneByDoc = { "REQUIREMENTS.md": "specify", "ARCHITECTURE.md": "plan", "TASKS.md": "tasks", "QA_SECURITY.md": "review" };
      const paths = Object.keys(payload.artifacts || {});
      let s = state;
      paths.forEach((p) => {
        if (doneByDoc[p] && doneByDoc[p] !== payload.start_node) s = setStep(s, doneByDoc[p], "done");
      });
      if (["review", "deploy"].includes(payload.start_node)) s = setStep(s, "implement", "done");
      const restored = Object.entries(payload.artifacts || {}).map(([path, content]) => ({
        path,
        content,
        kind: path.endsWith(".md") ? "doc" : "code",
        phase: null,
      }));
      return addSystem(
        { ...s, artifacts: [...s.artifacts, ...restored] },
        `↻ Continúa la corrida ${payload.from_run_id} desde ${PHASE_NAME[payload.start_node] || payload.start_node}: ` +
          `se reutilizan ${restored.length} artefacto(s) y la fase tiene ${payload.extra_attempts} reintento(s) más.`,
        false,
        null,
        "key"
      );
    }
    case "phase_start": {
      let s = closeBubble(setStep(state, phase, "active"), phase);
      s = { ...s, loopStep: "context", typingPhase: phase };
      return addSystem(s, `${payload.role_name} · ${payload.phase_label}`, false, null, "phase", phase);
    }
    case "message_delta": {
      let s = appendDelta({ ...state, loopStep: "action" }, phase, payload.text);
      if (s.typingPhase === phase) s = { ...s, typingPhase: null };
      return s;
    }
    case "artifact_created": {
      const s = { ...state, artifacts: [...state.artifacts, { ...payload, phase }] };
      const idx = s.lastBubbleByPhase[phase];
      if (idx === undefined) return s;
      const chat = s.chat.slice();
      chat[idx] = { ...chat[idx], artifactCount: (chat[idx].artifactCount || 0) + 1 };
      return { ...s, chat };
    }
    case "phase_end":
      return setStep(closeBubble({ ...state, typingPhase: null }, phase), phase, "done");
    case "retry":
      return addSystem(
        closeBubble(state, phase),
        `Reintentando llamada al LLM en ${phase} (intento ${payload.attempt})…`
      );
    case "validation_failed": {
      const why = payload.reasons?.length ? `: ${payload.reasons.join("; ")}` : "";
      return addSystem(
        closeBubble({ ...state, loopStep: "verify" }, phase),
        `${PHASE_NAME[phase] || phase} no pasó la verificación${why} — repite (verify → repeat)`,
        false,
        null,
        "key",
        phase
      );
    }
    case "guardrail_triggered": {
      const icon = { block: "🛑", ask: "✋", warn: "⚠️" }[payload.action] || "🛡️";
      const where = payload.path ? ` en ${payload.path}` : "";
      return addSystem(
        { ...state, guardrails: [...state.guardrails, { ...payload, phase }] },
        `${icon} Guardrail ${payload.rail} · ${payload.rule} → ${payload.action}${where}: ${payload.detail}`,
        payload.action === "block"
      );
    }
    case "permission_denied":
      return addSystem(
        { ...state, tools: [...state.tools, { ...payload, phase, denied: true }] },
        `⛔ Permiso denegado (${payload.role} → ${payload.tool}): ${payload.reason}`,
        true
      );
    case "tool_call":
      return { ...state, tools: [...state.tools, { ...payload, phase }] };
    case "usage":
      return { ...state, usage: [...state.usage, { ...payload, phase }] };
    case "context_window":
      return { ...state, contextWindows: [...state.contextWindows, { ...payload, phase }] };
    case "context_quality":
      return { ...state, contextQuality: [...state.contextQuality, { ...payload, phase }] };
    case "kg_updated":
      return addSystem(
        { ...state, kg: payload },
        payload.skipped
          ? "Grafo de conocimiento: sin cambios."
          : `🕸️ Grafo de conocimiento actualizado: ${payload.entities} páginas en el vault.`
      );
    case "atlassian_sync": {
      // Un fallo de Jira/Confluence no corta la corrida: se avisa y sigue.
      if (!payload.ok) {
        return addSystem(state, `⚠️ No se pudo sincronizar con Jira/Confluence: ${payload.error}`, true);
      }
      const links = [
        ...(payload.issues || []).map((i) => ({ label: `${i.key} · ${i.rf}`, url: i.url })),
        ...(payload.workspace_issues_url ? [{ label: "Historias del workspace", url: payload.workspace_issues_url }] : []),
        ...(payload.page ? [{ label: "Requisitos en Confluence", url: payload.page.url }] : []),
      ];
      const n = payload.issues?.length || 0;
      const parts = [
        ...(n ? [`${n} historia(s) sincronizada(s) con Jira`] : []),
        ...(payload.page ? ["requisitos publicados en Confluence"] : []),
      ];
      return addSystem(
        { ...state, atlassian: payload },
        `🔗 ${parts.join(" y ") || "Atlassian: nada para sincronizar"}:`,
        false,
        links
      );
    }
    case "confluence_page": {
      if (!payload.ok) {
        return addSystem(state, `⚠️ No se pudo publicar ${payload.document} en Confluence: ${payload.error}`, true);
      }
      return addSystem(
        state,
        `📄 ${payload.document} ${payload.page.created ? "publicado" : "actualizado"} en Confluence (subpágina de la corrida):`,
        false,
        [{ label: payload.page.title, url: payload.page.url }]
      );
    }
    case "brain_context": {
      if (!payload.ok) {
        return addSystem(state, `⚠️ Cerebro CIX: no se pudo leer ${payload.ref}: ${payload.error}`, true);
      }
      const n = payload.entidades?.length || 0;
      const avisos = payload.warnings?.length ? ` · ${payload.warnings.length} dato(s) sin certificar` : "";
      return addSystem(
        { ...state, brain: payload },
        `🧠 Cerebro CIX: ${payload.ref} · ${payload.nombre} (${payload.certificacion}, confianza ${payload.confianza}) con ${n} entidad(es) relacionada(s)${avisos}.`
      );
    }
    case "brain_delivered": {
      if (payload.skipped) return addSystem(state, `⏭️ Cerebro CIX: ${payload.reason}.`);
      if (!payload.ok) {
        const errs = payload.errores?.length ? ` (${payload.errores.join("; ")})` : "";
        return addSystem(state, `⚠️ Cerebro CIX: no se pudo devolver el Entregable: ${payload.motivo}${errs}`, true);
      }
      const codes = Object.values(payload.codigos || {}).join(", ");
      return addSystem(
        state,
        `🧠 Entregable ${codes} devuelto al Cerebro CIX (construye ${payload.ref}): ${payload.estado}.`
      );
    }
    case "custom_gate": {
      const verdict = payload.result === "PASA" ? "✅ autorizó el pase" : `⛔ bloqueó (ciclo ${payload.cycle} de ${payload.max_cycles})`;
      const back = payload.result === "PASA" ? "" : ` · vuelve a ${phaseName(payload.target)}`;
      return addSystem(state, `🛂 ${payload.name}: ${verdict}${back}`, payload.result !== "PASA", null, "key", phase);
    }
    case "github_publish": {
      // Solo se publica lo que pasó el Review gate; un fallo de GitHub no corta la corrida.
      if (payload.skipped) {
        return addSystem({ ...state, github: payload }, `⏭️ GitHub: ${payload.reason}.`);
      }
      if (!payload.ok) {
        return addSystem({ ...state, github: payload }, `⚠️ No se pudo publicar en GitHub: ${payload.error}`, true);
      }
      const repoText = payload.repo.created ? "repo creado" : "repo existente";
      const ciText = payload.ci ? " · con GitHub Actions corriendo los tests" : "";
      return addSystem(
        { ...state, github: payload },
        `🐙 Publicado en GitHub (${repoText}, rama ${payload.branch})${ciText}:`,
        false,
        [
          { label: `PR #${payload.pr.number}`, url: payload.pr.url },
          { label: payload.repo.full_name, url: payload.repo.url },
        ]
      );
    }
    case "intervention_required":
      return addSystem(
        {
          ...state,
          intervention: {
            pending: true,
            runId: event.run_id,
            reason: payload.reason,
            cycles: payload.cycles,
            findings: payload.findings || [],
            qaReport: payload.qa_report || "",
            canRetry: payload.can_retry,
            retriesLeft: payload.interventions_left,
            timeoutSeconds: payload.timeout_seconds,
            since: event.ts,
          },
          status: "esperando decisión humana",
          typingPhase: null,
        },
        `🧑‍⚖️ ${payload.reason} La corrida está en pausa: una persona decide cómo seguir.`,
        false,
        null,
        "key"
      );
    case "intervention_result": {
      const text = {
        retry: `🧑 Indicación humana: “${payload.text}” — vuelve a Implement con un ciclo más.`,
        override: "⚠️ Una persona aceptó el riesgo y forzó el pase del Review gate.",
        abort: payload.timed_out
          ? "⏱️ Nadie respondió a tiempo: se corta la corrida."
          : "✋ Una persona decidió cortar la corrida.",
      }[payload.action] || `Decisión humana: ${payload.action}`;
      return addSystem(
        { ...state, intervention: { ...state.intervention, pending: false, action: payload.action, text: payload.text }, status: "trabajando…" },
        text,
        payload.action === "abort",
        null,
        "key"
      );
    }
    case "gate_override":
      return addSystem(
        { ...state, gateOverride: payload },
        `📝 Override registrado en QA_SECURITY.md. Justificación: “${payload.justification}”` +
          (payload.open_findings?.length ? ` · hallazgos abiertos: ${payload.open_findings.join(", ")}` : ""),
        true
      );
    case "approval_required":
      return addSystem(
        {
          ...state,
          approval: { pending: true, runId: event.run_id, reason: payload.reason, kind: payload.kind || "deploy" },
          status: "esperando aprobación",
        },
        `✋ ${payload.reason}`,
        false,
        null,
        "key"
      );
    case "approval_result":
      return addSystem(
        { ...state, approval: { pending: false, approved: payload.approved }, status: "trabajando…" },
        payload.kind === "guardrail"
          ? payload.approved
            ? "Una persona aprobó seguir pese al guardrail."
            : "Una persona no aprobó seguir (o venció el tiempo de espera)."
          : payload.approved
            ? "Deploy aprobado por una persona."
            : "Deploy rechazado (o venció el tiempo de espera).",
        false,
        null,
        "key"
      );
    case "phase_failed":
      return setStep(closeBubble({ ...state, typingPhase: null }, phase), phase, "error");
    case "review_gate": {
      const text = `Review gate: ${payload.result}` + (payload.result === "BLOQUEA" ? ` (ciclo ${payload.cycle})` : "");
      return addSystem({ ...state, loopStep: "verify" }, text, payload.result === "BLOQUEA", null, "key", "review");
    }
    case "loop_back": {
      if (!["human", "review"].includes(payload.from)) {
        // un gate personalizado devuelve la cadena a un rol anterior
        const target = phase;
        const s = {
          ...state,
          typingPhase: null,
          loopStep: "repeat",
          loopBanner: `🔁 ${phaseName(payload.from)} bloqueó el pase: la cadena vuelve a ${phaseName(target)} con su feedback (ciclo ${payload.cycle}).`,
        };
        return setStep(setStep(s, target, "active"), payload.from, null);
      }
      let s = {
        ...state,
        typingPhase: null,
        loopStep: "repeat",
        loopBanner:
          payload.from === "human"
            ? "🧑 Una persona intervino: el grafo vuelve a Implement con su indicación y el feedback de QA (humano en el loop)."
            : `🔁 Review bloqueó el pase — el grafo vuelve a Implement con el feedback de QA (ciclo ${payload.cycle}). Esto es el Agent Loop operando a nivel de todo el SDLC.`,
      };
      s = setStep(s, "implement", "active");
      s = setStep(s, "review", null);
      return s;
    }
    case "run_blocked": {
      if (payload.gate) {
        return setStep(
          { ...state, typingPhase: null, status: "bloqueado", blockedBanner: `🚫 ${payload.reason} Se corta la corrida en vez de saltarse el gate.` },
          payload.gate,
          "error"
        );
      }
      let s = {
        ...state,
        typingPhase: null,
        blockedBanner: payload.reason?.startsWith("El Deploy")
          ? `✋ ${payload.reason}`
          : `🚫 El loop no convergió tras ${payload.cycles} ciclo(s) de Review: se corta la corrida en vez de saltarse el gate. Requiere intervención humana (ver bloque 4 de la agenda: riesgos de un Review gate que se ignora).`,
        status: "bloqueado",
      };
      return payload.reason?.startsWith("El Deploy") ? s : setStep(s, "review", "error");
    }
    case "run_failed":
      return addSystem(
        closeAllBubbles({ ...state, status: "falló", running: false, typingPhase: null }),
        `Corrida fallida: ${payload.reason || "sin detalle"}`,
        true
      );
    case "run_complete": {
      const status = payload.blocked
        ? `terminó bloqueada — ${payload.artifact_count} artefactos, ${payload.elapsed_seconds}s`
        : payload.gate_override
          ? `listo con override humano del Review gate — ${payload.artifact_count} artefactos, ${payload.elapsed_seconds}s`
          : `listo — ${payload.artifact_count} artefactos, ${payload.elapsed_seconds}s`;
      return addSystem(
        closeAllBubbles({ ...state, status, running: false, typingPhase: null }),
        `Flujo terminado en ${payload.elapsed_seconds}s.`,
        false,
        null,
        "key"
      );
    }
    case "error": {
      let s = closeAllBubbles(phase ? setStep(state, phase, "error") : state);
      s = addSystem(s, `Error (${payload.role_name || "sistema"}): ${payload.message}`, true);
      return { ...s, status: "error", running: false, typingPhase: null };
    }
    default:
      return state;
  }
}
