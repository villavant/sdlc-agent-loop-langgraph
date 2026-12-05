"""Harness: lo que rodea al modelo para convertirlo en agente.

- `policy`   qué herramientas puede usar cada rol y con qué argumentos
- `hooks`    código que corre antes/después de cada herramienta
- `sandbox`  ejecución acotada de código generado (tests)
- `gateway`  punto único por el que pasan las herramientas (aplica todo lo anterior)
- `approval` aprobación humana antes de Deploy
"""
