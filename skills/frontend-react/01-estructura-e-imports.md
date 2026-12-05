---
nombre: Estructura e imports que existen
roles: architect, tech_lead, developer
resumen: src/main.jsx monta <App/>; un componente por archivo, chico; cada import local apunta a un archivo que entregás en esta misma respuesta (o que ya existe); solo paquetes de package.json.
---
```
index.html            # <div id="root"> + <script type="module" src="/src/main.jsx">
package.json          # react, react-dom, vite, @vitejs/plugin-react, tailwindcss, @tailwindcss/vite, vitest, @testing-library/react, jsdom
vite.config.js        # plugins: react() y tailwindcss(); ver el skill de calidad de UI
src/index.css         # @import "tailwindcss";
src/main.jsx          # importa ./index.css y monta <App />
src/main.jsx          # createRoot(document.getElementById("root")).render(<App />)
src/App.jsx
src/components/<Nombre>.jsx   # uno por archivo, < 150 líneas
src/lib/<logica>.js           # lógica pura (validaciones, cálculos): fácil de testear
src/data/<mock>.js            # datos de ejemplo (correos @example.com)
src/**/<Nombre>.test.jsx
```
- **Antes de cerrar la respuesta, repasá cada `import ... from "./..."`:** el
  archivo tiene que estar entre los que entregás o en "Código actual del
  producto". Un import a un archivo inexistente rompe la app entera.
- Preferí varios archivos chicos a uno grande: un archivo largo es el que se
  corta al llegar al límite de salida.
- Sin backend real: los datos salen de `src/data/` o de `localStorage`
  (envuelto en try/catch).
- Si hay rutas, `react-router-dom` con rutas relativas a `/`.
