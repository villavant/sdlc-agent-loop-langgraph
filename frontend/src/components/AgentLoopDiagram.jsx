import { Fragment } from "react";
import { RefreshCw } from "lucide-react";
import { Card, CardTitle } from "./ui/card";
import { cn } from "../lib/utils";
import { ACCENT_HEX, ORB_BY_LOOP_STEP, Orb } from "../lib/orbs";

const STEPS = [
  { id: "context", label: "gather context" },
  { id: "action", label: "take action" },
  { id: "verify", label: "verify work" },
  { id: "repeat", label: "repeat" },
];

export default function AgentLoopDiagram({ activeStep }) {
  return (
    <Card>
      <CardTitle className="flex items-center gap-1.5">
        <RefreshCw className="size-3.5 text-accent" /> Agent Loop (concepto transversal)
      </CardTitle>
      <div className="flex flex-wrap items-center gap-1.5">
        {STEPS.map((s, i) => (
          <Fragment key={s.id}>
            <div
              className={cn(
                "flex flex-1 basis-[110px] items-center justify-center gap-1.5 rounded-full border border-border bg-panel-2 px-1.5 py-2 text-center text-[11.5px] text-muted-foreground",
                activeStep === s.id && "border-accent text-foreground"
              )}
            >
              {activeStep === s.id && (
                <Orb state={ORB_BY_LOOP_STEP[s.id]} size={20} color={ACCENT_HEX} label={s.label} />
              )}
              {s.label}
            </div>
            {i < STEPS.length - 1 && <div className="text-sm text-muted-foreground">→</div>}
          </Fragment>
        ))}
      </div>
      <div className="mt-1.5 text-[11.5px] text-muted-foreground">
        Cada fase SDD corre este loop puro adentro (valida su propia salida y reintenta). El Review gate lo corre
        otra vez a nivel de todo el SDLC: si bloquea, vuelve a Implement con el feedback de QA como contexto nuevo.
      </div>
    </Card>
  );
}
