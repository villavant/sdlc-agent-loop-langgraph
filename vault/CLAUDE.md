# Esquema del vault (léelo antes de tocar nada)

Este vault sigue el patrón "LLM wiki": fuentes inmutables, páginas generadas y este archivo como esquema. Se abre tal cual en Obsidian (Graph View) y alimenta el Diccionario y el Grafo del dashboard.

## Capas
- `raw/`: copias inmutables de las fuentes (documentos SDD de cada corrida, documentos sueltos). No se editan.
- `wiki/`: una página por entidad. Frontmatter plano (`id`, `codigo`, `tipo`, `titulo`, `run`, `estado`, `fuente`) y un cuerpo con la definición en el primer párrafo.
- `graph.json`, `index.md`, `log.md`: derivados; se regeneran.

## Tipos de página
`concepto` y `modulo` (`wiki/conceptos`, `wiki/sistema`) se editan a mano. El resto (`corrida`, `fuente`, `requisito`, `criterio`, `componente`, `decision`, `tarea`, `test`, `hallazgo`) se **regenera** al ingestar; no los edites, corrige la fuente.

## Reglas
1. La primera frase tras el título es la definición (una a tres frases, sin jerga innecesaria). El Diccionario la muestra tal cual.
2. Las relaciones van en `## Relaciones` como `- **relación**: [[id|etiqueta]], ...`. Relaciones válidas: `criterio_de`, `cubre`, `implementa`, `decide_sobre`, `afecta`, `verifica`, `requiere`, `define`, `implementado_en`, `relacionado`.
3. La dirección va de lo que depende hacia aquello de lo que depende (la tarea *cubre* el requisito).
4. IDs estables: `RF-01`, `CA-01.1`, `CMP-01`, `ADR-001`, `T-01`, `H-01`. Cada corrida los antepone con su fecha en el `id` de página (`20260917-225140-RF-01`).
5. Corridas con `estado: legado` no tienen IDs; solo aportan estructura, no relaciones entre fases.

## Operaciones
- Ingestar: `python -m knowledge.ingest artifacts/<run>` o `--all-runs`, o un documento/carpeta (docx, pdf, md).
- Consultar: `python -m knowledge.query` (ver `knowledge/query.py`); el agente usa la herramienta `query_graph`.
- Lint: `python -m knowledge.lint` (huecos de cobertura, huérfanos, enlaces rotos, IDs duplicados).
