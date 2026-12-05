"""La configuración preestablecida, descrita para mostrarla en el dashboard:
qué guardrails ya trae la plataforma y con qué límites corre el loop si un
workspace no define los suyos.

Sin LangChain/LangGraph (no importa `graph.py`), para que el modo replay siga
arrancando sin esos paquetes. `evals/test_workspace_config.py` verifica que
los límites de acá coincidan con las constantes reales de `graph.py`.
"""

# Mismos valores que MAX_REVIEW_CYCLES / MAX_VALIDATION_RETRIES de graph.py y
# los defaults de HUMAN_ON_BLOCK / REQUIRE_APPROVAL de integration_settings.py.
LOOP_DEFAULTS = {
    "max_review_cycles": 2,
    "max_validation_retries": 2,
    "human_on_block": True,
    "require_approval": False,
    # None = según el proveedor (ver llm.CONTEXT_BUDGET_BY_PROVIDER)
    "context_budget": None,
}

# Los rieles de guardrails/rails.py, en el formato "SI ... ENTONCES ...".
BUILTIN_GUARDRAILS = [
    {"etapa": "entrada", "si": "el requerimiento intenta manipular a los agentes (ignorar instrucciones, revelar claves, cambiar de rol)", "entonces": "bloquea"},
    {"etapa": "entrada", "si": "el requerimiento trae un DNI, una tarjeta válida o un correo", "entonces": "lo enmascara y sigue"},
    {"etapa": "salida", "si": "un archivo generado trae un DNI, una tarjeta válida o un correo", "entonces": "lo enmascara y sigue"},
    {"etapa": "salida", "si": "un archivo generado contiene una API key, un token o una contraseña", "entonces": "bloquea y pide de nuevo"},
    {"etapa": "salida", "si": "el código generado usa eval, exec, os.system, shell=True o pickle", "entonces": "bloquea y pide de nuevo"},
]
