import { useEffect } from "react";
import { X } from "lucide-react";
import LlmRoleConfig from "./LlmRoleConfig";
import IntegrationsConfig from "./IntegrationsConfig";
import GraphConstitutionViewer from "./GraphConstitutionViewer";

export default function SettingsModal({ open, onClose }) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-6 pt-16"
      onClick={onClose}
    >
      <div
        className="flex w-full max-w-[720px] flex-col gap-[18px] rounded-xl border border-border bg-background p-[18px] shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-foreground">Configuración</h2>
          <button
            type="button"
            onClick={onClose}
            title="Cerrar"
            className="rounded-md p-1.5 text-muted-foreground hover:bg-panel-2 hover:text-foreground"
          >
            <X className="size-4" />
          </button>
        </div>
        <LlmRoleConfig />
        <IntegrationsConfig
          only={["llm"]}
          title="Presupuesto de contexto"
          intro="Tokens de entrada que se consideran sanos por fase: la línea roja del visor de contexto y el puntaje de Presupuesto. No corta nada. Vacío = según el proveedor."
        />
        <IntegrationsConfig
          only={["human"]}
          title="Humano en el loop"
          intro="Dónde se pausa el pipeline para que una persona decida. Aplica desde la próxima corrida, sin reiniciar."
        />
        <IntegrationsConfig exclude={["human", "llm"]} />
        <GraphConstitutionViewer />
      </div>
    </div>
  );
}
