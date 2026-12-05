---
nombre: Checklist de QA para Python
roles: qa_security
resumen: lógica separada del punto de entrada, validación de entradas, errores explícitos, sin eval/exec/secretos, Decimal para dinero, tests con casos borde.
---
Reportá cada punto que falle como hallazgo H-xx (lo primero es **bloqueante**):
- [ ] El código importa y corre: cada import apunta a un archivo entregado; el punto de entrada existe.
- [ ] Cada RF de REQUIREMENTS.md tiene código que lo implementa; nada fuera de alcance.
- [ ] La lógica está separada del CLI/entrada-salida y se puede testear sin ejecutar el programa.
- [ ] Las entradas externas se validan y los errores esperados dan mensajes claros (sin `except Exception: pass`).
- [ ] Sin `eval`, `exec`, `os.system`, `shell=True`, ni secretos o datos personales reales.
- [ ] Montos con `Decimal`; fechas con zona horaria cuando importa.
- [ ] Hay tests de camino feliz, casos borde y errores esperados; cada uno indica qué RF verifica.
