---
nombre: Checklist de QA para React
roles: qa_security
resumen: imports a archivos existentes, montaje en main.jsx, listas con key, labels accesibles, validación con mensajes visibles, sin secretos ni datos reales.
---
Revisá y reportá cada punto que falle como hallazgo H-xx (lo primero es
**bloqueante**: la app no arranca):
- [ ] Cada import local apunta a un archivo entregado (o ya existente en el producto) — si no, `REVIEW_GATE: BLOQUEA`.
- [ ] Ningún archivo quedó cortado (llaves y etiquetas JSX cerradas, el componente exporta algo).
- [ ] `src/main.jsx` monta `<App />` en `#root`; los paquetes importados están en `package.json`.
- [ ] Listas renderizadas con `key` estable (no el índice si se pueden reordenar).
- [ ] Inputs con `<label>` asociado; botones con texto o `aria-label`.
- [ ] Validaciones con mensaje visible al usuario, no solo `console.error`.
- [ ] Sin API keys ni datos personales reales; datos de ejemplo con `@example.com`.
- [ ] Hay tests de la lógica principal y al menos uno de un componente.
- [ ] Calidad de producto (reportalo como hallazgo, no bloqueante salvo que falte lo básico): Tailwind configurado (`@import "tailwindcss"` en `src/index.css`, importado en `main.jsx`); listados con búsqueda y filtro; estados de carga, vacío y error; formularios con validación por campo; se ve bien a 360 px; foco visible.
