Objetivo del producto
- CLI que calcula una regresión lineal simple desde un CSV de dos columnas.

Historias de usuario
RF-01 — Calcular pendiente, intersección y R² desde un CSV
- CA-01.1 — Valida que el CSV exista y tenga exactamente dos columnas numéricas.
- CA-01.2 — Imprime pendiente, intersección y R² con formato fijo.

RF-02 — Predecir y para un x dado con --predict
- CA-02.1 — Con --predict imprime la predicción; si x no es número, error y salida distinta de 0.

RF-03 — Portabilidad sin dependencias externas
- CA-03.1 — Solo biblioteca estándar de Python.

Alcance
- Regresión lineal simple. Fuera de alcance: gráficos, persistencia.
