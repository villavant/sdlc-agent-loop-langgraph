# Constitution — Frontend en React

Perfil para requerimientos que son claramente de interfaz/frontend (ej. "una
página que muestre X", "un formulario para Y"). Elegilo desde el selector de
"Perfil de proyecto" del formulario antes de correr el pipeline.

- **Stack:** React + Vite, JavaScript plano (sin TypeScript salvo que se
  pida explícitamente). Componentes funcionales con hooks, nada de clases.
- **Estilos:** Tailwind CSS para utilidades de layout/espaciado/color; si
  hace falta un componente de UI complejo (dropdown, tabs, dialog), preferir
  un primitivo accesible tipo Radix antes que reinventarlo a mano.
- **Estado:** estado local con `useState`/`useReducer` alcanza para la
  mayoría de los casos de un producto de este tamaño; no traer una librería de estado global
  (Redux, Zustand) salvo que el requerimiento realmente lo justifique.
- **Accesibilidad:** todo elemento interactivo (botón, link, input) debe ser
  operable por teclado y tener un label o `aria-label` — no depender solo de
  color para transmitir estado (ej. error/éxito).
- **Calidad:** componentes con lógica no trivial (validación, transformación
  de datos) deben incluir al menos un test.
- **Seguridad:** nunca usar `dangerouslySetInnerHTML` con contenido que
  venga de input de usuario sin sanitizar.
- **Trazabilidad:** cada decisión técnica relevante (elección de librería de
  UI, estructura de componentes/carpetas) queda registrada en
  ARCHITECTURE.md con su justificación (ADR corto).
- **Alcance:** no agregar pantallas ni interacciones fuera de lo que
  describe REQUIREMENTS.md sin pasar de nuevo por la fase Specify.
