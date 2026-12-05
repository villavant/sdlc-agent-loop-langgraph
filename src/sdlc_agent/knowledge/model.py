"""Modelo común del grafo de conocimiento: tipos de nodo, relaciones y rutas."""

import os
import re
from dataclasses import dataclass, field

from sdlc_agent import paths

BASE_DIR = paths.PROJECT_ROOT
VAULT_DIR = paths.VAULT_DIR


def project_vault_dir(project_id):
    """Vault particionado por workspace: cada proyecto acumula su propio
    grafo bajo `vault/projects/<project_id>/`, aislado del vault global y
    del de otros proyectos. Sin `project_id`, se usa el vault global de
    siempre (compatibilidad con runs sin workspace)."""
    if not project_id:
        return VAULT_DIR
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", project_id).strip("-") or "default"
    return os.path.join(VAULT_DIR, "projects", safe)

# prefijo de ID -> tipo de nodo
TYPE_BY_PREFIX = {
    "RF": "requisito",
    "CA": "criterio",
    "CMP": "componente",
    "ADR": "decision",
    "T": "tarea",
    "H": "hallazgo",
}
# Documento "hogar" de cada tipo de ID: ahí se DEFINE; en cualquier otro
# documento un ID solo se REFERENCIA.
HOME_DOC = {
    "RF": "REQUIREMENTS.md",
    "CA": "REQUIREMENTS.md",
    "CMP": "ARCHITECTURE.md",
    "ADR": "ARCHITECTURE.md",
    "T": "TASKS.md",
    "H": "QA_SECURITY.md",
}

# (tipo_origen, tipo_destino) -> relación. La dirección va siempre del que
# depende hacia de lo que depende: la tarea "cubre" el requisito, no al revés.
RELATIONS = {
    ("criterio", "requisito"): "criterio_de",
    ("componente", "requisito"): "cubre",
    ("tarea", "requisito"): "cubre",
    ("tarea", "componente"): "implementa",
    ("decision", "componente"): "decide_sobre",
    ("decision", "requisito"): "decide_sobre",
    ("hallazgo", "requisito"): "afecta",
    ("hallazgo", "tarea"): "afecta",
    ("hallazgo", "componente"): "afecta",
    ("hallazgo", "criterio"): "afecta",
    ("test", "requisito"): "verifica",
    ("test", "tarea"): "verifica",
    ("test", "criterio"): "verifica",
    ("corrida", "requisito"): "requiere",
}

# Orden y etiqueta de las secciones del diccionario.
SECTIONS = [
    ("concepto", "Conceptos"),
    ("modulo", "Sistema"),
    ("corrida", "Corridas"),
    ("fuente", "Documentos fuente"),
    ("requisito", "Requisitos"),
    ("criterio", "Criterios de aceptación"),
    ("componente", "Componentes"),
    ("decision", "Decisiones (ADR)"),
    ("tarea", "Tareas"),
    ("test", "Tests"),
    ("hallazgo", "Hallazgos de QA"),
]

DIR_BY_TYPE = {
    "concepto": "conceptos",
    "modulo": "sistema",
    "corrida": "corridas",
    "fuente": "fuentes",
    "requisito": "requisitos",
    "criterio": "criterios",
    "componente": "componentes",
    "decision": "adrs",
    "tarea": "tareas",
    "test": "tests",
    "hallazgo": "hallazgos",
}


def relation_for(type_a, type_b):
    """Devuelve (origen_es_a, relación) o None si el par no tiene sentido."""
    if (type_a, type_b) in RELATIONS:
        return True, RELATIONS[(type_a, type_b)]
    if (type_b, type_a) in RELATIONS:
        return False, RELATIONS[(type_b, type_a)]
    return None


def run_key(run_id):
    """`20260917-225140-una-regresion` -> `20260917-225140` (corto y estable)."""
    m = re.match(r"\d{8}-\d{6}", run_id)
    return m.group(0) if m else re.sub(r"[^A-Za-z0-9_-]+", "-", run_id).strip("-")


@dataclass
class Entity:
    uid: str            # nombre único de la página: `<scope>-<código>`
    code: str           # `RF-01`
    type: str
    title: str
    definition: str = ""
    scope: str = ""     # run_key o slug del documento
    run: str = ""
    source: str = ""
    estado: str = "con-ids"   # con-ids | legado | extraido-llm | semilla
    edges: list = field(default_factory=list)   # (relación, uid_destino)

    def add_edge(self, rel, dst_uid):
        edge = (rel, dst_uid)
        if edge not in self.edges and dst_uid != self.uid:
            self.edges.append(edge)
