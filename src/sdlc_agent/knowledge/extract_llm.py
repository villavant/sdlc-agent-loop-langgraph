"""Extracción LLM del residuo: solo para documentos sin IDs estables.

Es la etapa más cara del pipeline, así que:
- corre por chunk (no por documento entero) y solo si `KG_EXTRACT_MODEL` está
  configurado (proveedor: `KG_EXTRACT_PROVIDER`, por defecto el de `LLM_PROVIDER`);
- cada resultado se cachea por hash de (modelo + chunk + versión del esquema),
  así reingestar un documento sin cambios cuesta 0 llamadas;
- la salida es estructurada (Pydantic) y limitada a tipos y relaciones
  conocidos: el LLM no inventa vocabulario.
"""

import hashlib
import json
import os
import re
from typing import List, Literal

from pydantic import BaseModel, Field

from sdlc_agent.knowledge.model import VAULT_DIR

SCHEMA_VERSION = "1"
_CHUNK_CHARS = 3500


class ExtEntity(BaseModel):
    code: str = Field(description="Código único dentro del documento: RF-01, CMP-01, T-01, H-01, ADR-001")
    type: Literal["requisito", "componente", "decision", "tarea", "hallazgo"]
    title: str = Field(description="Título corto (máx. 12 palabras)")
    definition: str = Field(description="Una frase que define la entidad, tomada del texto")


class ExtRelation(BaseModel):
    src: str = Field(description="code de la entidad que depende")
    dst: str = Field(description="code de la entidad de la que depende")
    rel: Literal["cubre", "implementa", "decide_sobre", "afecta"]


class Extraction(BaseModel):
    entities: List[ExtEntity] = []
    relations: List[ExtRelation] = []


_PROMPT = (
    "Extraé del siguiente fragmento de documentación de software las entidades "
    "(requisitos, componentes, decisiones, tareas, hallazgos) y las relaciones "
    "entre ellas. No inventes nada que no esté en el texto; si no hay "
    "entidades claras, devolvé listas vacías. Usá códigos como RF-01, CMP-01, "
    "T-01, H-01, ADR-001, únicos en este fragmento.\n\n---\n{chunk}\n---"
)


def chunk_markdown(text, max_chars=_CHUNK_CHARS):
    """Parte por encabezados y agrupa hasta `max_chars`."""
    parts = re.split(r"(?m)^(?=#{1,3}\s)", text)
    chunks, cur = [], ""
    for part in parts:
        if cur and len(cur) + len(part) > max_chars:
            chunks.append(cur.strip())
            cur = ""
        cur += part
        while len(cur) > max_chars * 2:
            chunks.append(cur[:max_chars].strip())
            cur = cur[max_chars:]
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def _cache_path(vault, key):
    d = os.path.join(vault, ".cache", "extract")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{key}.json")


def extract_chunk(llm, model_name, chunk, vault=None, stats=None):
    vault = vault or VAULT_DIR
    stats = stats if stats is not None else {}
    key = hashlib.sha256(f"{SCHEMA_VERSION}|{model_name}|{chunk}".encode()).hexdigest()[:32]
    path = _cache_path(vault, key)
    if os.path.isfile(path):
        stats["cache_hits"] = stats.get("cache_hits", 0) + 1
        with open(path, encoding="utf-8") as f:
            return Extraction.model_validate(json.load(f))
    result = llm.with_structured_output(Extraction).invoke(_PROMPT.format(chunk=chunk))
    if not isinstance(result, Extraction):
        result = Extraction.model_validate(result)
    stats["llm_calls"] = stats.get("llm_calls", 0) + 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result.model_dump(), f, ensure_ascii=False)
    return result


def get_extract_llm():
    """(llm, nombre) o (None, None) si no hay modelo configurado."""
    model = os.environ.get("KG_EXTRACT_MODEL", "").strip()
    if not model:
        return None, None
    from langchain.chat_models import init_chat_model

    provider = os.environ.get("KG_EXTRACT_PROVIDER") or os.environ.get("LLM_PROVIDER")
    kwargs = {"model_provider": provider} if provider else {}
    return init_chat_model(model, temperature=0, **kwargs), model
