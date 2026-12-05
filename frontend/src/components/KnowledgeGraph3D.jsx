import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ForceGraph3D from "react-force-graph-3d";
import * as THREE from "three";
import SpriteText from "three-spritetext";
import { Focus } from "lucide-react";
import { Card } from "./ui/card";
import NodeDetailPanel from "./NodeDetailPanel";
import { GraphControls, GroupLegend, toggleIn } from "./GraphFilters";
import { COLOR_HEX, TYPE_LABEL, TYPE_ORDER, subsetGraph } from "../lib/graphStyle";

const HEIGHT = 620;
// Tema claro CIX BCP: fondo blanco, tinta y enlaces en azul BCP, sin brillo
// ni animaciones (el bloom + pulso anterior quedaba "arbolito de navidad").
const BACKGROUND = "#ffffff";
const INK = "#202e44";
const INK_DIM = "#b3bccb";
const LINK = "#002a8d";
const LINK_DIM = "#dce3ee";

const sid = (x) => x.id ?? x;

export default function KnowledgeGraph3D({ graph, runs, initialId, onSelectId }) {
  // "" = todas las corridas: las corridas de un workspace se enlazan entre sí (itera_sobre, evoluciona_de).
  const [run, setRun] = useState("");
  const [showConcepts, setShowConcepts] = useState(true);
  const [hidden, setHidden] = useState(() => new Set());
  const [onlyGaps, setOnlyGaps] = useState(false);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [width, setWidth] = useState(900);
  const wrap = useRef(null);
  const fg = useRef(null);
  const fitted = useRef(false);
  const pendingFocus = useRef(initialId || null);
  // Geometrías y materiales compartidos: antes se creaban de nuevo por nodo en
  // cada cambio de selección.
  const geoCache = useRef(new Map());
  const matCache = useRef(new Map());

  const geometry = (radius) => {
    const key = radius.toFixed(1);
    if (!geoCache.current.has(key)) geoCache.current.set(key, new THREE.SphereGeometry(radius, 24, 24));
    return geoCache.current.get(key);
  };
  const material = (key, make) => {
    if (!matCache.current.has(key)) matCache.current.set(key, make());
    return matCache.current.get(key);
  };

  useEffect(
    () => () => {
      geoCache.current.forEach((g) => g.dispose());
      matCache.current.forEach((m) => m.dispose());
    },
    []
  );

  // react-force-graph muta los nodos (x, y, z): se le pasan copias estables.
  const data = useMemo(() => {
    const { nodes, edges } = subsetGraph(graph, run, showConcepts, { hidden, onlyGaps });
    fitted.current = false;
    return { nodes: nodes.map((n) => ({ ...n })), links: edges.map((e) => ({ source: e.source, target: e.target, rel: e.rel })) };
  }, [graph, run, showConcepts, hidden, onlyGaps]);

  const byId = useMemo(() => Object.fromEntries(data.nodes.map((n) => [n.id, n])), [data]);
  const ordered = useMemo(
    () => [...data.nodes].sort((a, b) => TYPE_ORDER.indexOf(a.tipo) - TYPE_ORDER.indexOf(b.tipo) || a.codigo.localeCompare(b.codigo)),
    [data]
  );
  const neighbors = useMemo(() => {
    const m = {};
    data.links.forEach((l) => {
      const s = sid(l.source), t = sid(l.target);
      (m[s] ||= new Set()).add(t);
      (m[t] ||= new Set()).add(s);
    });
    return m;
  }, [data]);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // Gravedad suave al centro: sin ella, los nodos sin conexiones se van muy
  // lejos y el encuadre automático deja el grafo real diminuto. Es una fuerza
  // d3 mínima (función de alpha) para no depender de la copia interna de d3-force-3d.
  useEffect(() => {
    const gravity = (alpha) => {
      data.nodes.forEach((n) => {
        if (n.x == null) return;
        n.vx -= n.x * 0.06 * alpha;
        n.vy -= n.y * 0.06 * alpha;
        n.vz -= n.z * 0.06 * alpha;
      });
    };
    gravity.initialize = () => {};
    // el motor crea su layout en el primer frame: se configura un par de frames después
    let raf2;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        try {
          fg.current?.d3Force("gravity", gravity);
          fg.current?.d3Force("charge")?.strength(-55);
        } catch {
          /* sin gravedad extra: el grafo igual se dibuja */
        }
      });
    });
    return () => {
      cancelAnimationFrame(raf1);
      if (raf2) cancelAnimationFrame(raf2);
    };
  }, [data]);

  const selected = selectedId ? byId[selectedId] : null;
  const isActive = useCallback(
    (id) => !selectedId || id === selectedId || neighbors[selectedId]?.has(id),
    [selectedId, neighbors]
  );

  // Vuela la cámara hasta el nodo, como en el diccionario de referencia.
  const flyTo = useCallback((node) => {
    if (!node || node.x == null || !fg.current) return;
    const dist = 110;
    const len = Math.hypot(node.x, node.y, node.z) || 1;
    const k = 1 + dist / len;
    fg.current.cameraPosition({ x: node.x * k, y: node.y * k, z: node.z * k }, node, 1000);
  }, []);

  const select = useCallback(
    (id) => {
      setSelectedId(id);
      onSelectId?.(id);
      if (id) flyTo(byId[id]);
    },
    [byId, flyTo, onSelectId]
  );

  const step = (delta) => {
    if (!ordered.length) return;
    const i = ordered.findIndex((n) => n.id === selectedId);
    select(ordered[(i + delta + ordered.length) % ordered.length].id);
  };

  const nodeObject = useCallback(
    (n) => {
      const active = isActive(n.id);
      const r = 3.2 + Math.min(6, n.degree * 0.7);
      const group = new THREE.Group();
      const color = COLOR_HEX[n.tipo] || "#888888";
      const sphere = new THREE.Mesh(
        geometry(r),
        material(`node|${color}|${active}`, () =>
          new THREE.MeshLambertMaterial({ color, transparent: true, opacity: active ? 0.95 : 0.18 })
        )
      );
      group.add(sphere);
      // aro: azul BCP si está seleccionado, rojo si tiene un hueco de cobertura
      if (n.id === selectedId || n.gaps.length) {
        const ring = n.id === selectedId ? LINK : "#d0342c";
        group.add(
          new THREE.Mesh(
            geometry(r * 1.28),
            material(`ring|${ring}|${active}`, () =>
              new THREE.MeshBasicMaterial({ color: ring, transparent: true, opacity: active ? 0.38 : 0.1, side: THREE.BackSide })
            )
          )
        );
      }
      const label = new SpriteText(n.codigo.length > 24 ? `${n.codigo.slice(0, 23)}…` : n.codigo);
      label.color = active ? INK : INK_DIM;
      label.textHeight = n.id === selectedId ? 4.6 : 3.4;
      label.position.set(0, r + 4, 0);
      label.material.depthWrite = false;
      group.add(label);
      return group;
    },
    // geometry/material leen refs estables
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [isActive, selectedId]
  );

  const linkActive = (l) => !selectedId || sid(l.source) === selectedId || sid(l.target) === selectedId;

  const onEngineStop = () => {
    if (pendingFocus.current && byId[pendingFocus.current]) {
      flyTo(byId[pendingFocus.current]);
      pendingFocus.current = null;
      fitted.current = true;
      return;
    }
    if (!fitted.current) {
      fitted.current = true;
      fg.current?.zoomToFit(600, 25);
    }
  };

  const gapCount = data.nodes.filter((n) => n.gaps.length).length;

  return (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <GraphControls
          graph={graph}
          run={run}
          onRun={(r) => { setRun(r); setSelectedId(null); onSelectId?.(null); }}
          runs={runs}
          showConcepts={showConcepts}
          onShowConcepts={setShowConcepts}
          onlyGaps={onlyGaps}
          onOnlyGaps={setOnlyGaps}
        />
        <button
          type="button"
          onClick={() => fg.current?.zoomToFit(600, 25)}
          className="flex items-center gap-1.5 rounded-md border border-border bg-panel-2 px-2.5 py-1.5 text-[12px] text-muted-foreground hover:border-accent hover:text-foreground"
        >
          <Focus className="size-3.5" /> Encuadrar
        </button>
        <span className="ml-auto text-[12px] text-muted-foreground">
          {data.nodes.length} nodos · {data.links.length} relaciones · <span className={gapCount ? "text-err" : ""}>{gapCount} con huecos</span>
        </span>
      </div>

      <Card className="relative !p-0 overflow-hidden" style={{ height: HEIGHT }}>
        <div ref={wrap} className="absolute inset-0">
          <ForceGraph3D
            ref={fg}
            graphData={data}
            width={width}
            height={HEIGHT}
            backgroundColor={BACKGROUND}
            showNavInfo={false}
            nodeThreeObject={nodeObject}
            nodeLabel={(n) => `${n.codigo} · ${TYPE_LABEL[n.tipo] || n.tipo}`}
            linkColor={(l) => (linkActive(l) ? LINK : LINK_DIM)}
            linkOpacity={0.55}
            linkWidth={(l) => (selectedId && linkActive(l) ? 1.4 : 0.4)}
            linkDirectionalParticles={(l) => (selectedId && linkActive(l) ? 3 : 0)}
            linkDirectionalParticleWidth={1.8}
            linkDirectionalParticleSpeed={0.009}
            cooldownTicks={140}
            onEngineStop={onEngineStop}
            onNodeClick={(n) => select(n.id)}
            onBackgroundClick={() => select(null)}
          />
        </div>
        <NodeDetailPanel
          node={selected}
          links={data.links}
          byId={byId}
          index={Math.max(0, ordered.findIndex((n) => n.id === selectedId))}
          total={ordered.length}
          onSelect={select}
          onClose={() => select(null)}
          onPrev={() => step(-1)}
          onNext={() => step(1)}
        />
        {!selected && (
          <div className="pointer-events-none absolute bottom-3 left-4 text-[11.5px] text-muted-foreground">
            Arrastrá para rotar · rueda para acercar · click en un nodo para ver su página
          </div>
        )}
      </Card>

      <GroupLegend hidden={hidden} onToggle={(g) => setHidden((h) => toggleIn(h, g))} />
    </div>
  );
}
