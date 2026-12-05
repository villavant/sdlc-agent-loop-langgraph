import { ThinkingOrb } from "thinking-orbs";

// Una animación distinta por agente, elegida por lo que hace cada fase.
export const ORB_BY_PHASE = {
  specify: "composing", // redacta requisitos
  plan: "shaping", // da forma a la arquitectura
  tasks: "weaving", // teje el plan en tareas
  implement: "working", // escribe código
  review: "searching", // barre el código buscando problemas
  deploy: "connecting", // conecta todo para desplegar
};

// Agent Loop: gather context -> take action -> verify -> repeat.
export const ORB_BY_LOOP_STEP = {
  context: "searching",
  action: "composing",
  verify: "solving",
  repeat: "breathing",
};

// `color` necesita un hex: mismos valores que --color-phase-* en index.css.
export const PHASE_HEX = {
  specify: "#0a47f0",
  plan: "#7a3fd8",
  tasks: "#0b7f86",
  implement: "#2e7d0f",
  review: "#b35c00",
  deploy: "#d9480f",
};
export const ACCENT_HEX = "#002a8d";
// roles personalizados del workspace (--color-phase-custom en index.css)
export const CUSTOM_HEX = "#a3367a";

// thinking-orbs solo trae tablas para estos tamaños: otro valor revienta el
// render (y deja la app en blanco), así que se ajusta al más cercano.
const ORB_SIZES = [20, 32, 64];
const snapSize = (size) => ORB_SIZES.reduce((best, s) => (Math.abs(s - size) < Math.abs(best - size) ? s : best));

// La app es siempre clara (tema CIX BCP): con theme="auto", un sistema en
// modo oscuro dibujaría tinta clara sobre fondo blanco.
export function Orb({ state = "working", size = 20, color, label, ...props }) {
  return <ThinkingOrb state={state} size={snapSize(size)} theme="light" color={color} aria-label={label} {...props} />;
}

export function PhaseOrb({ phase, size = 20, ...props }) {
  return (
    <Orb
      state={ORB_BY_PHASE[phase] || "working"}
      size={size}
      color={PHASE_HEX[phase] || CUSTOM_HEX}
      label={`${phase}: pensando`}
      {...props}
    />
  );
}
