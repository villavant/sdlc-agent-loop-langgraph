"""CLI chica para imprimir el diagrama Mermaid del grafo de LangGraph sin
levantar el servidor ni gastar ninguna llamada al LLM — útil para pegarlo en
https://mermaid.live y mostrarlo en el bloque 5 (framework de adopción /
"así se diseña un agente propio") sin depender de la demo en vivo.

Uso:
    python3 export_graph.py                # imprime a stdout
    python3 export_graph.py > graph.mmd     # lo guarda a un archivo
"""

from sdlc_agent.core.graph import mermaid_diagram

if __name__ == "__main__":
    print(mermaid_diagram())
