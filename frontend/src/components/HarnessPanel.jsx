import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Card, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { NotificationBell } from "./ui/notification-bell";
import { approveDeploy } from "../api";

const fmt = (n) => (n == null ? "—" : n.toLocaleString("es-PE"));
const fmtScore = (n) => (n == null ? "—" : Math.round(n));
const scoreVariant = (n) => (n == null ? "default" : n >= 80 ? "ok" : n >= 50 ? "warn" : "err");

// Acciones de los guardrails; "avisa" y "pide aprobación" solo las usan los del workspace.
const ACTION_LABEL = { block: "bloquea", redact: "redacta", warn: "avisa", ask: "pide aprobación" };
const ACTION_VARIANT = { block: "err", redact: "warn", ask: "warn", warn: "default" };
// Qué le pasa a la corrida con cada acción (la leyenda del panel).
const ACTION_HELP = [
  ["block", "rechaza la entrega y el agente la rehace (reintento). Si la corrida siguió, el reintento salió limpio; si se repite en todos los intentos, la fase falla."],
  ["redact", "tapa el dato en el archivo guardado (ej. [EMAIL]) y sigue. En archivos de test solo avisa, para no romper los datos de prueba."],
  ["warn", "solo lo registra: no cambia nada ni frena la corrida."],
  ["ask", "pausa la corrida hasta que una persona apruebe o rechace."],
];

function GuardrailLegend({ actions }) {
  const shown = ACTION_HELP.filter(([a]) => actions.has(a));
  if (!shown.length) return null;
  return (
    <details className="mb-3 rounded-md border border-border bg-panel-2 px-2.5 py-1.5 text-[11.5px]">
      <summary className="cursor-pointer text-muted-foreground">¿Qué significa cada acción?</summary>
      <ul className="mt-1.5 flex flex-col gap-1">
        {shown.map(([a, text]) => (
          <li key={a} className="flex items-baseline gap-2">
            <Badge variant={ACTION_VARIANT[a]} className="shrink-0">{ACTION_LABEL[a]}</Badge>
            <span className="text-muted-foreground">{text}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function ApprovalBar({ approval }) {
  const [sending, setSending] = useState(false);
  // Una corrida puede pedir varias aprobaciones (guardrails del workspace, Deploy):
  // cada pedido nuevo vuelve a habilitar los botones.
  useEffect(() => {
    if (approval?.pending) setSending(false);
  }, [approval?.pending, approval?.reason]);
  if (!approval?.pending) return null;
  const send = async (approved) => {
    setSending(true);
    await approveDeploy(approval.runId, approved);
  };
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-warn bg-warn/10 px-3 py-2.5 text-[12.5px] text-warn">
      <span>✋ {approval.reason}</span>
      <span className="flex gap-2">
        <Button size="sm" disabled={sending} onClick={() => send(true)}>
          {approval.kind === "guardrail" ? "Aprobar y seguir" : "Aprobar Deploy"}
        </Button>
        <Button size="sm" variant="outline" disabled={sending} onClick={() => send(false)}>Rechazar</Button>
      </span>
    </div>
  );
}

export default function HarnessPanel({ guardrails, tools, usage, contextQuality = [], approval }) {
  const blocks = guardrails.filter((g) => g.action === "block").length;
  const denied = tools.filter((t) => t.denied).length;
  const calls = tools.filter((t) => !t.denied).length;
  const empty = !guardrails.length && !tools.length && !usage.length && !contextQuality.length && !approval;
  if (empty) return null;

  const totals = usage.reduce(
    (acc, u) => ({
      chars: acc.chars + (u.context_chars || 0),
      inp: acc.inp + (u.input_tokens || 0),
      out: acc.out + (u.output_tokens || 0),
      hasTokens: acc.hasTokens || u.input_tokens != null,
    }),
    { chars: 0, inp: 0, out: 0, hasTokens: false }
  );
  const mode = usage[0]?.context_mode;

  return (
    <Card>
      <CardTitle className="flex items-center justify-between gap-1.5">
        <span className="flex items-center gap-1.5">
          <ShieldCheck className="size-3.5 text-accent" /> Harness y guardrails
        </span>
        <NotificationBell
          count={blocks + denied}
          size={28}
          color={denied ? "orange" : "red"}
          title={`${blocks} guardrails bloqueados, ${denied} permisos denegados`}
        />
      </CardTitle>
      <ApprovalBar approval={approval} />
      <div className="mb-3 flex flex-wrap gap-2">
        <Badge variant={blocks ? "err" : "default"}>{guardrails.length} guardrails ({blocks} bloqueos)</Badge>
        <Badge>{calls} llamadas a herramientas</Badge>
        <Badge variant={denied ? "warn" : "default"}>{denied} permisos denegados</Badge>
        {mode && <Badge>contexto: {mode}</Badge>}
      </div>

      {guardrails.length > 0 && <GuardrailLegend actions={new Set(guardrails.map((g) => g.action))} />}
      {guardrails.length > 0 && (
        <ul className="mb-3 flex flex-col gap-1.5 text-[12px]">
          {guardrails.map((g, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-2 rounded-md border border-border px-2.5 py-1.5">
              <Badge variant={ACTION_VARIANT[g.action] || "warn"}>{ACTION_LABEL[g.action] || g.action}</Badge>
              <span className="font-mono text-[11px] text-muted-foreground">{g.rule}</span>
              <span>{g.detail}</span>
              {g.path && <span className="text-muted-foreground">· {g.path}</span>}
            </li>
          ))}
        </ul>
      )}

      {tools.length > 0 && (
        <ul className="mb-3 flex flex-col gap-1 text-[12px]">
          {tools.map((t, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-2 text-muted-foreground">
              <Badge variant={t.denied ? "err" : t.ok === false ? "warn" : "ok"}>{t.denied ? "denegado" : t.ok === false ? "error" : "ok"}</Badge>
              <span className="font-mono text-foreground">{t.tool}</span>
              <span>{t.role}</span>
              {t.denied ? <span>{t.reason}</span> : t.tool === "run_tests" ? <span>{t.passed ? "tests pasan" : "tests fallan"} · {t.ms} ms</span> : t.path ? <span>{t.path}</span> : null}
            </li>
          ))}
        </ul>
      )}

      {usage.length > 0 && (
        <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-left text-[12px] [&_td]:pr-3 [&_th]:pr-3">
          <thead className="text-[10.5px] uppercase text-muted-foreground">
            <tr><th className="py-1 font-medium">Fase</th><th className="font-medium">Contexto (car.)</th><th className="font-medium">Tokens in</th><th className="font-medium">Tokens out</th></tr>
          </thead>
          <tbody>
            {usage.map((u, i) => (
              <tr key={i} className="border-t border-border">
                <td className="py-1">{u.role_name}</td>
                <td>{fmt(u.context_chars)}</td>
                <td>{fmt(u.input_tokens)}</td>
                <td>{fmt(u.output_tokens)}</td>
              </tr>
            ))}
            <tr className="border-t border-border font-semibold">
              <td className="py-1">Total</td>
              <td>{fmt(totals.chars)}</td>
              <td>{totals.hasTokens ? fmt(totals.inp) : "—"}</td>
              <td>{totals.hasTokens ? fmt(totals.out) : "—"}</td>
            </tr>
          </tbody>
        </table>
        </div>
      )}

      {contextQuality.length > 0 && (
        <>
          <div className="mt-3 overflow-x-auto">
          <table className="w-full whitespace-nowrap text-left text-[12px] [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-[10.5px] uppercase text-muted-foreground">
              <tr>
                <th className="py-1 font-medium">Fase</th>
                <th className="font-medium">Calidad</th>
                <th className="font-medium">Presupuesto</th>
                <th className="font-medium">Redundancia</th>
                <th className="font-medium">Convergencia</th>
                <th className="font-medium">Consistencia</th>
              </tr>
            </thead>
            <tbody>
              {contextQuality.map((c, i) => (
                <tr key={i} className="border-t border-border">
                  <td className="py-1">{c.role_name}</td>
                  <td><Badge variant={scoreVariant(c.score)}>{fmtScore(c.score)}</Badge></td>
                  <td><Badge variant={scoreVariant(c.budget)}>{fmtScore(c.budget)}</Badge></td>
                  <td><Badge variant={scoreVariant(c.redundancy)}>{fmtScore(c.redundancy)}</Badge></td>
                  <td><Badge variant={scoreVariant(c.convergence)}>{fmtScore(c.convergence)}</Badge></td>
                  <td><Badge variant={scoreVariant(c.consistency)}>{fmtScore(c.consistency)}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          <details className="mt-2.5">
            <summary className="cursor-pointer text-[12px] text-muted-foreground">
              ¿Qué significa esto?
            </summary>
            <div className="mt-2 flex flex-col gap-1.5 rounded-md border border-border bg-background p-2.5 text-[11.5px] text-muted-foreground">
              <div>
                <strong className="text-foreground">Presupuesto</strong> — qué tan lejos está esta fase del
                límite de tokens del proveedor. Bajo = se está por pasar del límite (riesgo de que la corrida
                falle).
              </div>
              <div>
                <strong className="text-foreground">Redundancia</strong> — cuánto de lo que se le manda al
                agente es contenido viejo repetido en vez de comprimido/resumido. Bajo = mucho bulto
                innecesario en el contexto.
              </div>
              <div>
                <strong className="text-foreground">Convergencia</strong> — si el loop de Review está
                progresando o repitiendo el mismo bloqueo. Aparece "—" hasta que el loop arranca (recién a
                partir del primer "REVIEW_GATE: BLOQUEA"); bajo = el feedback de QA se repite ciclo a ciclo.
              </div>
              <div>
                <strong className="text-foreground">Consistencia</strong> — referencias cruzadas rotas entre
                documentos (ej. una tarea que menciona un requisito que no existe, o un requisito sin ninguna
                tarea que lo cubra). Bajo = hay inconsistencias, ver el detalle debajo de la tabla.
              </div>
              <div className="mt-1 flex items-center gap-3 border-t border-border pt-1.5">
                <span className="flex items-center gap-1.5">
                  <Badge variant="ok">80-100</Badge> bien
                </span>
                <span className="flex items-center gap-1.5">
                  <Badge variant="warn">50-79</Badge> revisar
                </span>
                <span className="flex items-center gap-1.5">
                  <Badge variant="err">&lt;50</Badge> problema
                </span>
              </div>
            </div>
          </details>
          {contextQuality.some((c) => c.issues?.length > 0) && (
            <ul className="mt-2 flex flex-col gap-1 text-[12px] text-muted-foreground">
              {contextQuality.flatMap((c) =>
                (c.issues || []).map((issue, j) => (
                  <li key={`${c.phase}-${j}`} className="flex gap-2">
                    <Badge variant="warn">consistencia</Badge>
                    <span>{issue}</span>
                  </li>
                ))
              )}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}
