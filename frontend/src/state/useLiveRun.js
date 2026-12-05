import { useEffect, useReducer } from "react";
import { runReducer, initialRunState } from "./runReducer";
import { getActiveRun, getRunEvents, subscribeEvents } from "../api";

const RESET = "__reset__";

function reducer(state, event) {
  return event.type === RESET ? initialRunState : runReducer(state, event);
}

// Corrida en vivo de UN workspace (`projectId`; vacío = "sin workspace").
// Al cambiar de workspace se limpia la vista y se vuelve a suscribir. Si ese
// workspace ya tiene una corrida en curso (otra laptop del grupo la inició, o
// se recargó la página), primero se reconstruye con lo ya grabado y después
// sigue por SSE, sin repetir eventos.
export function useLiveRun(projectId) {
  const [state, dispatch] = useReducer(reducer, initialRunState);

  useEffect(() => {
    let cancelled = false;
    let buffer = []; // eventos SSE que llegan mientras se carga lo ya grabado
    let caughtUp = false;
    dispatch({ type: RESET });

    const unsubscribe = subscribeEvents(projectId, (event) => {
      if (caughtUp) dispatch(event);
      else buffer.push(event);
    });

    (async () => {
      let lastSeq = -1;
      let runId = null;
      try {
        const { active } = await getActiveRun(projectId);
        // un replay se ve desde donde va: reconstruirlo mostraría la corrida entera de golpe
        if (active?.mode === "live" && active.run_id) {
          const { events = [] } = await getRunEvents(active.run_id);
          if (cancelled) return;
          runId = active.run_id;
          events.forEach(dispatch);
          if (events.length) lastSeq = events[events.length - 1].seq;
        }
      } catch {
        // sin corrida activa (o sin red): se sigue solo con el stream en vivo
      }
      if (cancelled) return;
      buffer.filter((e) => e.run_id !== runId || e.seq > lastSeq).forEach(dispatch);
      buffer = [];
      caughtUp = true;
    })();

    return () => {
      cancelled = true;
      unsubscribe();
    };
  }, [projectId]);

  return state;
}
