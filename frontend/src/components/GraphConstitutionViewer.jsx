import { useEffect, useState } from "react";
import { getConstitution, getGraph } from "../api";
import { Card } from "./ui/card";

const PRE_CLASS =
  "m-0 max-h-[260px] overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-background p-2.5 text-[11px]";

export default function GraphConstitutionViewer() {
  const [constitution, setConstitution] = useState("cargando…");
  const [graph, setGraph] = useState("cargando…");

  useEffect(() => {
    getConstitution()
      .then((d) => setConstitution(d.constitution || "(vacío)"))
      .catch(() => setConstitution("no se pudo cargar"));
    getGraph()
      .then((d) => setGraph(d.mermaid || d.error || "(sin datos)"))
      .catch(() => setGraph("no se pudo generar el diagrama"));
  }, []);

  return (
    <>
      <Card>
        <details>
          <summary className="cursor-pointer text-[12.5px] text-muted-foreground">
            Constitution del proyecto — perfil "default" (principios no negociables)
          </summary>
          <pre className={`mt-2.5 ${PRE_CLASS}`}>{constitution}</pre>
          <div className="mt-1.5 text-[11.5px] text-muted-foreground">
            Cada perfil vive en <code>constitutions/&lt;perfil&gt;.md</code> — elegí cuál usar en "Perfil de
            proyecto" antes de correr el pipeline. Se lee una sola vez por corrida y se inyecta como contexto en
            las fases.
          </div>
        </details>
      </Card>
      <Card>
        <details>
          <summary className="cursor-pointer text-[12.5px] text-muted-foreground">
            Cómo está armado el agente (grafo de LangGraph)
          </summary>
          <pre className={`mt-2.5 ${PRE_CLASS}`}>{graph}</pre>
          <div className="mt-1.5 text-[11.5px] text-muted-foreground">
            Pegá este texto en{" "}
            <a className="text-accent" href="https://mermaid.live" target="_blank" rel="noopener noreferrer">
              mermaid.live
            </a>{" "}
            para verlo dibujado.
          </div>
        </details>
      </Card>
    </>
  );
}
