---
nombre: Tests con Vitest y Testing Library
roles: developer, qa_security
resumen: la lógica de src/lib se prueba como funciones puras; los componentes con render + screen + fireEvent; datos de prueba @example.com.
---
```js
// vite.config.js
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({ plugins: [react(), tailwindcss()], test: { environment: "jsdom" } });
```
```jsx
// src/lib/validar.test.js — lógica pura primero (lo más barato de probar)
import { describe, expect, it } from "vitest";
import { esCorreoValido } from "./validar";

describe("esCorreoValido", () => {
  it("acepta un correo bien formado", () => expect(esCorreoValido("ana@example.com")).toBe(true));
  it("rechaza uno sin dominio", () => expect(esCorreoValido("ana@")).toBe(false));
});
```
```jsx
// src/components/Formulario.test.jsx
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import Formulario from "./Formulario";

describe("Formulario", () => {
  it("muestra un error si falta el nombre", () => {
    render(<Formulario onGuardar={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /guardar/i }));
    expect(screen.getByText(/el nombre es obligatorio/i)).toBeTruthy();
  });
});
```
- Buscá por rol y texto visible (`getByRole`, `getByLabelText`), no por clases.
