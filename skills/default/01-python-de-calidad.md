---
nombre: Python de calidad de producto
roles: architect, developer
resumen: módulo de lógica pura separado del punto de entrada (CLI con argparse); tipado y docstrings; errores explícitos y códigos de salida; validación de entradas; pytest con casos borde; sin eval/exec ni secretos.
---
Aunque sea un script, entregalo como lo entregaría un equipo profesional:

```
<paquete>/__init__.py
<paquete>/core.py      # lógica pura: funciones chicas, tipadas, sin input()/print()/sys.exit()
<paquete>/cli.py       # argparse: parsea argumentos, llama a core, imprime, devuelve código de salida
<paquete>/errors.py    # excepciones propias si hace falta (ValidationError, NotFound…)
tests/test_core.py     # pytest, parametrizado
```
- Funciones con type hints y docstring de una línea con lo que devuelven y cuándo fallan.
- Validá toda entrada externa al borde (CLI, archivo, red) y fallá con un mensaje claro; no dejes pasar `None` ni tipos raros hacia la lógica.
- Errores esperados como excepciones con mensaje accionable; el CLI las traduce a `stderr` + código de salida distinto de 0. Nada de `except Exception: pass`.
- Archivos: `pathlib`, `with open(..., encoding="utf-8")`, y limitá tamaños cuando leas entradas externas.
- Dinero con `Decimal`, fechas con `datetime` con zona horaria; nada de floats para montos.
- Logging con `logging` (no `print` para diagnóstico) y sin datos personales.
- Prohibido: `eval`, `exec`, `os.system`, `shell=True`, secretos en el código.
- Tests con `pytest.mark.parametrize`: camino feliz, casos borde (vacío, límites, tipos inválidos) y cada error esperado; comentario `# Verifica: RF-xx, T-xx`.
- Un ejemplo de uso en un docstring del módulo o en `README.md`.
