"""Ingesta al vault: corridas del pipeline y documentos sueltos.

Etapas (de barata a cara; ver el plan):
  1. convertir a markdown sin LLM            (convert.py)
  2. saltar lo que no cambió, por hash        (manifest)
  3. parsear IDs de forma determinística      (parse.py)
  4. extraer con LLM SOLO documentos sin IDs  (extract_llm.py, opcional, cacheado)

Uso:
    python -m knowledge.ingest artifacts/<run_id>        # una corrida
    python -m knowledge.ingest --all-runs                # todas las de artifacts/
    python -m knowledge.ingest docs/negocio.pdf docs/    # documentos sueltos
    python -m knowledge.ingest --force ...               # ignora el manifest
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

from sdlc_agent import paths
from sdlc_agent.knowledge import extract_llm
from sdlc_agent.knowledge.convert import to_markdown
from sdlc_agent.knowledge.model import BASE_DIR, DIR_BY_TYPE, SECTIONS, VAULT_DIR, Entity
from sdlc_agent.knowledge.pages import iter_pages, wiki_dir, write_entities
from sdlc_agent.knowledge.sources import LocalDocsSource
from sdlc_agent.knowledge.parse import parse_run

SDD_DOCS = ("REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md", "QA_SECURITY.md")
_GENERATED_TYPES = set(DIR_BY_TYPE) - {"concepto", "modulo"}


def _sha(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _manifest_path(vault):
    return os.path.join(vault, ".manifest.json")


def load_manifest(vault):
    try:
        with open(_manifest_path(vault), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"runs": {}, "docs": {}}


def save_manifest(vault, manifest):
    os.makedirs(vault, exist_ok=True)
    with open(_manifest_path(vault), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1, sort_keys=True)


def _remove_generated_pages(vault, key, field="run"):
    removed = 0
    for p in iter_pages(vault):
        if p[field] == key and p["tipo"] in _GENERATED_TYPES:
            os.remove(p["path"])
            removed += 1
    return removed


def _log(vault, message):
    os.makedirs(vault, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    with open(os.path.join(vault, "log.md"), "a", encoding="utf-8") as f:
        f.write(f"- [{stamp}] {message}\n")


def write_index(vault):
    """`index.md`: puerta de entrada del vault (Obsidian) con conteos por tipo."""
    pages = list(iter_pages(vault))
    lines = [
        "# Índice del vault",
        "",
        "Generado por `python -m knowledge.ingest`. Las páginas de corridas y "
        "documentos se regeneran; los conceptos y el sistema se editan a mano.",
        "",
    ]
    for type_, label in SECTIONS:
        group = sorted((p for p in pages if p["tipo"] == type_), key=lambda p: p["id"])
        if not group:
            continue
        lines.append(f"## {label} ({len(group)})")
        if type_ in ("concepto", "modulo", "corrida", "fuente"):
            lines += [f"- [[{p['id']}|{p['codigo']}]] — {p['titulo']}" for p in group]
        else:
            runs = sorted({p["run"] for p in group})
            lines.append(f"{len(group)} páginas en {len(runs)} corrida(s); navegá desde la página de la corrida.")
        lines.append("")
    with open(os.path.join(vault, "index.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def requirement_from_db(run_id):
    from sdlc_agent.storage import db

    try:
        conn = db.connect()
        try:
            row = conn.execute("SELECT requirement FROM runs WHERE run_id=?", (run_id,)).fetchone()
        finally:
            conn.close()
        return row[0] if row and row[0] else None
    except Exception:  # noqa: BLE001 - sin base (o sin tabla) no hay requerimiento
        return None


def _bundle_hash(artifacts_dir):
    h = hashlib.sha256()
    for root, _, files in sorted(os.walk(artifacts_dir)):
        for fname in sorted(files):
            p = os.path.join(root, fname)
            try:
                with open(p, "rb") as f:
                    h.update(os.path.relpath(p, artifacts_dir).encode())
                    h.update(f.read())
            except OSError:
                continue
    return h.hexdigest()


def ingest_run(run_id, artifacts_dir, requirement=None, vault=None, force=False, base_run_id=None):
    """Agrega una corrida al vault. Devuelve estadísticas; no llama a ningún LLM.
    `base_run_id`: la corrida del mismo workspace sobre la que iteró esta."""
    vault = vault or VAULT_DIR
    manifest = load_manifest(vault)
    bundle = _bundle_hash(artifacts_dir)
    prev = manifest["runs"].get(run_id)
    if prev and prev["hash"] == bundle and not force:
        return {"run_id": run_id, "skipped": True, "entities": prev["entities"]}

    if requirement is None:
        requirement = requirement_from_db(run_id)
    entities = parse_run(run_id, artifacts_dir, requirement=requirement, base_run_id=base_run_id)
    if base_run_id:
        # los enlaces a la versión anterior solo si esa página existe (un RF
        # nuevo no tiene versión anterior: sería un link roto para el lint)
        existing = {p["id"] for p in iter_pages(vault)}
        for e in entities.values():
            e.edges = [(rel, dst) for rel, dst in e.edges
                       if rel not in ("itera_sobre", "evoluciona_de") or dst in existing]
    _remove_generated_pages(vault, run_id)
    write_entities(entities, vault)

    # fuentes inmutables: solo los documentos SDD (el código vive en artifacts/)
    raw = os.path.join(vault, "raw", run_id)
    os.makedirs(raw, exist_ok=True)
    for name in SDD_DOCS + tuple(f for f in os.listdir(artifacts_dir) if re.match(r"ADR-\d+\.md$", f)):
        src = os.path.join(artifacts_dir, name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(raw, name))

    manifest["runs"][run_id] = {"hash": bundle, "entities": len(entities)}
    save_manifest(vault, manifest)
    estado = next(iter(entities.values())).estado if entities else "?"
    _log(vault, f"ingest | corrida {run_id} | {len(entities)} páginas | {estado}")
    write_index(vault)
    _write_graph(vault)
    return {"run_id": run_id, "skipped": False, "entities": len(entities), "estado": estado}


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "doc"


def ingest_doc(path, vault=None, force=False, llm=None, model_name=None):
    """Agrega un documento suelto (docx/pdf/md/html/txt). El LLM de extracción
    es opcional: sin `KG_EXTRACT_MODEL` el documento entra como nodo fuente
    con su primer párrafo como definición, sin entidades derivadas."""
    vault = vault or VAULT_DIR
    manifest = load_manifest(vault)
    with open(path, "rb") as f:
        digest = _sha(f.read())
    key = os.path.abspath(path)
    prev = manifest["docs"].get(key)
    if llm is None and model_name is None:
        llm, model_name = extract_llm.get_extract_llm()
    marker = f"{digest}|{model_name or 'sin-llm'}"
    if prev and prev["hash"] == marker and not force:
        return {"doc": path, "skipped": True, "entities": prev["entities"], "llm_calls": 0, "cache_hits": 0}

    text = to_markdown(path)
    slug = _slug(os.path.splitext(os.path.basename(path))[0])
    first = next((l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")), slug)
    doc = Entity(
        uid=f"doc-{slug}",
        code=slug,
        type="fuente",
        title=os.path.basename(path),
        definition=first[:220],
        scope=slug,
        run=f"doc:{slug}",
        source=os.path.relpath(path, BASE_DIR) if path.startswith(BASE_DIR) else os.path.basename(path),
        estado="extraido-llm" if llm else "sin-extraccion",
    )
    entities = {doc.uid: doc}
    stats = {}
    if llm is not None:
        for chunk in extract_llm.chunk_markdown(text):
            res = extract_llm.extract_chunk(llm, model_name, chunk, vault=vault, stats=stats)
            local = {}
            for e in res.entities:
                uid = f"{slug}-{e.code}"
                if uid in entities:
                    continue
                entities[uid] = Entity(
                    uid=uid, code=e.code, type=e.type, title=e.title[:140], definition=e.definition[:220],
                    scope=slug, run=doc.run, source=doc.source, estado="extraido-llm",
                )
                local[e.code] = uid
                doc.add_edge("define", uid)
            for r in res.relations:
                if r.src in local and r.dst in local:
                    entities[local[r.src]].add_edge(r.rel, local[r.dst])

    _remove_generated_pages(vault, doc.run)
    write_entities(entities, vault)
    raw = os.path.join(vault, "raw", "docs")
    os.makedirs(raw, exist_ok=True)
    shutil.copyfile(path, os.path.join(raw, os.path.basename(path)))
    manifest["docs"][key] = {"hash": marker, "entities": len(entities)}
    save_manifest(vault, manifest)
    _log(vault, f"ingest | doc {os.path.basename(path)} | {len(entities)} páginas | llm_calls={stats.get('llm_calls', 0)} cache_hits={stats.get('cache_hits', 0)}")
    write_index(vault)
    _write_graph(vault)
    return {"doc": path, "skipped": False, "entities": len(entities), "llm_calls": stats.get("llm_calls", 0), "cache_hits": stats.get("cache_hits", 0)}


def _write_graph(vault):
    from sdlc_agent.knowledge.graph_store import write_graph_json

    write_graph_json(vault)


def _is_run_dir(path):
    return os.path.isdir(path) and any(os.path.isfile(os.path.join(path, n)) for n in SDD_DOCS)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Ingesta al vault de conocimiento")
    ap.add_argument("paths", nargs="*", help="carpeta de una corrida, documento o carpeta de documentos")
    ap.add_argument("--all-runs", action="store_true", help="todas las corridas de artifacts/")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--vault", default=None)
    args = ap.parse_args(argv)

    targets = list(args.paths)
    if args.all_runs:
        root = paths.ARTIFACTS_DIR
        targets += [os.path.join(root, d) for d in sorted(os.listdir(root)) if _is_run_dir(os.path.join(root, d))]
    if not targets:
        ap.error("indicá al menos una ruta o --all-runs")

    processed = skipped = 0
    for t in targets:
        if _is_run_dir(t):
            r = ingest_run(os.path.basename(os.path.normpath(t)), t, vault=args.vault, force=args.force)
            print(f"[corrida] {r['run_id']}: " + ("sin cambios (0 procesadas)" if r["skipped"] else f"{r['entities']} páginas ({r['estado']})"))
        elif os.path.isdir(t):
            for f in LocalDocsSource(t).documents():
                r = ingest_doc(f, vault=args.vault, force=args.force)
                print(f"[doc] {os.path.basename(f)}: " + ("sin cambios" if r["skipped"] else f"{r['entities']} páginas, llm_calls={r['llm_calls']}, cache_hits={r['cache_hits']}"))
                skipped += r["skipped"]; processed += not r["skipped"]
            continue
        elif os.path.isfile(t):
            r = ingest_doc(t, vault=args.vault, force=args.force)
            print(f"[doc] {os.path.basename(t)}: " + ("sin cambios" if r["skipped"] else f"{r['entities']} páginas, llm_calls={r['llm_calls']}, cache_hits={r['cache_hits']}"))
        else:
            print(f"[!] no existe: {t}", file=sys.stderr)
            return 2
        skipped += r["skipped"]; processed += not r["skipped"]
    print(f"listo: {processed} procesadas, {skipped} sin cambios")
    return 0


if __name__ == "__main__":
    sys.exit(main())
