# SDLC Agent Loop · Diagramas C4

Modelo C4 (Simon Brown): cada nivel hace zoom sobre el anterior. El diagrama dinámico es un complemento de C4: muestra en orden los mensajes de un flujo concreto, en vez de la estructura.

| Nivel | Archivo editable | Imagen |
| --- | --- | --- |
| 1 · Contexto | `c4_1_contexto.mmd` | `c4_1_contexto.png` |
| 2 · Contenedores | `c4_2_contenedores.mmd` | `c4_2_contenedores.png` |
| 3 · Componentes de la Aplicación | `c4_3a_componentes_app.mmd` | `c4_3a_componentes_app.png` |
| 3 · Componentes del Grafo de agentes | `c4_3b_componentes_grafo.mmd` | `c4_3b_componentes_grafo.png` |
| Dinámico · Una corrida en vivo | `c4_4_dinamico_corrida.mmd` | `c4_4_dinamico_corrida.png` |
| Despliegue · Azure | `despliegue_azure.drawio` | `despliegue_azure.png` ([guía](../../despliegue-azure.md)) |

El sistema es **un repo y una imagen Docker**. El dashboard (React) es un contenedor C4 aparte porque corre en el navegador, pero se compila dentro del `Dockerfile` y la aplicación FastAPI lo sirve en `/`, en el mismo origen que `/api`. En Azure eso es una sola Web App.

## Notación

| Color | Elemento C4 |
| --- | --- |
| Azul oscuro | Persona (también las pausas humanas del grafo) |
| Azul | Sistema / contenedor |
| Celeste | Componente |
| Gris | Sistema externo |
| Línea punteada | Límite del sistema o contenedor; en flechas, relación opcional |

## Cómo editar

- **`.mmd` (Mermaid):** VS Code con *Markdown Preview Mermaid Support* o [mermaid.live](https://mermaid.live). Exporta a PNG con `npx -p @mermaid-js/mermaid-cli mmdc -i archivo.mmd -o archivo.png -s 2 -b white -c config.json`, donde `config.json` es `{"flowchart":{"wrappingWidth":280}}`.
- En macOS 12 el Chrome que baja mermaid-cli no arranca: agrega `-p puppeteer.json` con `{"executablePath":"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}`.

- **`.drawio`:** draw.io (app de escritorio, [app.diagrams.net](https://app.diagrams.net) o la extensión *Draw.io Integration* de VS Code). Los íconos son los oficiales de Azure que trae draw.io. Exporta con *Archivo → Exportar como → PNG* (escala 2, fondo blanco).
- En el despliegue, el magenta marca los datos persistentes y los recuadros punteados, los límites (suscripción, resource group, grupos de servicios).

Los PNG no se regeneran solos: vuelve a exportarlos después de editar.
