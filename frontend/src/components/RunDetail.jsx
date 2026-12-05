import { useEffect, useState } from "react";
import { getProjects, getRunEvents, getRuns } from "../api";
import { runOrdinals, shortTitle } from "../lib/runLabel";
import { runReducer, initialRunState } from "../state/runReducer";
import RunLayout from "./RunLayout";
import ContinueRunPanel from "./ContinueRunPanel";
import { Card } from "./ui/card";
import { Button } from "./ui/button";

// A diferencia de la vista en vivo (useLiveRun, evento por evento vía SSE),
// acá se aplican todos los eventos de una corrida pasada de una sola pasada
// con el mismo runReducer — "ver una corrida pasada" sale casi gratis.
export default function RunDetail({ runId, onBack, onContinued }) {
  const [state, setState] = useState(null);
  const [label, setLabel] = useState(null);

  useEffect(() => {
    setLabel(null);
    Promise.all([getRuns(), getProjects()])
      .then(([r, p]) => {
        const run = (r.runs || []).find((x) => x.run_id === runId);
        if (!run) return;
        setLabel({
          n: runOrdinals(r.runs)[runId],
          title: run.requirement,
          status: run.status,
          workspace: (p.projects || []).find((x) => x.id === run.project_id)?.name,
        });
      })
      .catch(() => {});
  }, [runId]);

  useEffect(() => {
    let cancelled = false;
    setState(null);
    getRunEvents(runId).then((d) => {
      if (cancelled) return;
      const events = d.events || [];
      setState(events.reduce(runReducer, initialRunState));
    });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  return (
    <>
      <Card>
        <Button variant="secondary" onClick={onBack}>
          ← volver al historial
        </Button>
        <h2 className="mt-3 text-sm font-semibold text-foreground">
          {label ? `#${label.n} · ${shortTitle(label.title)}` : runId}
        </h2>
        <div className="text-[11px] text-muted-foreground">
          {label?.workspace ? `${label.workspace} · ` : ""}
          {runId}
        </div>
        {label?.status === "failed" && <ContinueRunPanel runId={runId} onContinued={onContinued} />}
      </Card>
      {state && <RunLayout run={state} runId={runId} />}
    </>
  );
}
