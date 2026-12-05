"""Telemetría a Application Insights (Azure Monitor + OpenTelemetry).

Se activa solo si existe `APPLICATIONINSIGHTS_CONNECTION_STRING` (en Azure la
pone la infraestructura, ver infra/main.bicep) y el paquete
`azure-monitor-opentelemetry` está instalado (`requirements-azure.txt`, que
instala la imagen de Docker). En local no hace nada.

Envía requests de FastAPI, llamadas HTTP salientes (Foundry, GitHub, Jira),
excepciones y logs de `logging`.
"""

import logging
import os

log = logging.getLogger(__name__)


def configure():
    """Llamar antes de crear la app de FastAPI, para que quede instrumentada."""
    if not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip():
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
    except ImportError:
        print("[sdlc-agent-loop] APPLICATIONINSIGHTS_CONNECTION_STRING definido pero falta "
              "azure-monitor-opentelemetry (pip install -r requirements-azure.txt): sin telemetría")
        return False
    configure_azure_monitor(logger_name="sdlc_agent")
    return True
