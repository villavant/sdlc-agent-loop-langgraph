---
nombre: Calidad de UI de producto (Tailwind + Radix)
roles: architect, developer
resumen: app con shell (header + contenido), listados con búsqueda, filtros, orden y paginación; estados de carga/vacío/error en toda pantalla; formularios con validación por campo; responsive y accesible; Tailwind (v4) con clases estándar; 8-15 datos de ejemplo realistas.
---
Una pantalla de producto no es una lista y un botón. Apuntá a lo que usaría un
equipo real el primer día.

**Setup de Tailwind (la Constitution lo pide; sin esto no hay estilos):**
```
package.json   # + tailwindcss, @tailwindcss/vite, lucide-react (íconos), @radix-ui/react-dialog si hay modales
vite.config.js # plugins: [react(), tailwindcss()]   (import tailwindcss from "@tailwindcss/vite")
src/index.css  # una sola línea: @import "tailwindcss";
src/main.jsx   # import "./index.css";
```
Usá solo clases estándar de Tailwind (sin `@theme` ni colores propios): el
visor de la plataforma las carga por CDN y lo demás no se vería.

**Layout y estilo**
- Shell: `<header>` con nombre del producto y navegación, y contenido en `mx-auto max-w-6xl p-4 sm:p-6`. Con 3 o más secciones, barra lateral.
- Cards `rounded-xl border border-slate-200 bg-white p-4 shadow-sm`; fondo `bg-slate-50`; un solo color de acento (ej. `indigo-600`) para acciones primarias.
- Espaciado consistente (`gap-4`/`gap-6`), texto base `text-sm`, títulos `font-semibold`; jerarquía visible entre título, subtítulo y metadatos.

**Listados (lo más común)**
- Buscador, al menos un filtro (estado, categoría o rango), orden por columna y paginación o "ver más"; contador "N resultados".
- Estado como `<span>` con color **y** texto (nunca solo color). Montos con `Intl.NumberFormat`, fechas con `toLocaleDateString`.
- Tabla en pantallas anchas (`overflow-x-auto`) y tarjetas en móvil. Click en una fila abre el detalle (panel o modal).

**Estados obligatorios en toda pantalla con datos**
- Carga (skeleton `animate-pulse`), vacío (mensaje + acción, ej. "Limpiar filtros"), error (mensaje + botón "Reintentar"), éxito (aviso con `role="status"`).
- Un componente `src/components/Estado.jsx` reutilizable y un hook `useXxx` por recurso; `src/lib/api.js` simula la API con `Promise` + `setTimeout` para que los estados se vean y pasen por el mismo camino que usaría una API real.

**Formularios**
- Validación por campo (al salir del campo y al enviar), mensaje bajo el campo con `aria-invalid` y `aria-describedby`; botón deshabilitado y "Guardando…" mientras envía; confirmación al terminar.
- Acciones destructivas piden confirmación en un diálogo (Radix `Dialog`: foco atrapado, Esc cierra).

**Responsive y accesibilidad**
- Mobile-first con `sm:`/`md:`/`lg:`; que no haya scroll horizontal a 360 px.
- `focus-visible:ring-2` en todo lo interactivo, contraste suficiente, `aria-live="polite"` para mensajes dinámicos.

**Datos de ejemplo (`src/data/`)**: 8-15 registros realistas con variedad (todos los estados, un monto grande, un campo opcional vacío, un nombre largo). Correos `@example.com`.

**Evitá:** una sola pantalla con un `<ul>`, estilos inline, "Lorem ipsum", un único registro de ejemplo, botones sin acción, pantallas sin estado vacío.
