"""Sincronización opcional del pipeline con Jira y Confluence.

Cuando la fase Specify entrega REQUIREMENTS.md, este módulo:
  1. crea (o actualiza) una Historia de Jira por cada requisito RF-xx, con
     sus criterios de aceptación CA-xx.y en la descripción;
  2. publica (o actualiza) REQUIREMENTS.md como página de Confluence, con
     una tabla de enlaces a esas Historias;
  3. enlaza cada Historia con la página (enlace remoto de Jira).

Habla directo con la API REST de Atlassian Cloud usando correo + token de
API (ver 08-Integracion-Atlassian-sugerida/sugerencia.md para el porqué de
REST en vez de MCP en el backend). Solo usa la librería estándar (+ certifi,
si está, para los certificados raíz).

Es idempotente por corrida: cada Historia lleva las etiquetas
`run-<run_id>` y `RF-xx`, y la página se busca por título. Volver a
sincronizar la misma corrida actualiza lo existente en vez de duplicarlo.

Además, a medida que las fases siguientes entregan ARCHITECTURE.md,
TASKS.md, QA_SECURITY.md y DEPLOYMENT.md, cada uno se publica como subpágina
de la de requisitos (`CONFLUENCE_CHILD_PAGES`, activado por defecto). QA se
actualiza en cada ciclo de Review: el historial de versiones muestra el loop.

Jira y Confluence se activan por separado (`JIRA_SYNC`, `CONFLUENCE_SYNC`);
cada uno necesita la cuenta de Atlassian (URL, correo, token) más su propia
clave (proyecto o espacio). La configuración se resuelve con
`integration_settings` (panel de la ruedita > .env > default); el token solo
se lee de .env. `ATLASSIAN_SYNC=off` apaga las dos.

Uso manual, para sincronizar una corrida ya terminada:
    python atlassian_sync.py <run_id>            # usa artifacts/<run_id>/
    python atlassian_sync.py <run_id> --dry-run  # solo muestra lo que haría
"""

import base64
import html
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

from sdlc_agent import paths
from sdlc_agent.config import integration_settings as settings

COMMON_VARS = ("ATLASSIAN_URL", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN")
# Todas las variables para tener Jira y Confluence a la vez.
REQUIRED_VARS = COMMON_VARS + ("JIRA_PROJECT_KEY", "CONFLUENCE_SPACE_KEY")
SOURCE_ARTIFACT = "REQUIREMENTS.md"
PIPELINE_LABEL = "sdlc-agent"
# Documentos que se publican como subpáginas de la de requisitos: archivo -> (título, fase).
CHILD_DOCS = {
    "ARCHITECTURE.md": ("Arquitectura", "Plan"),
    "TASKS.md": ("Tareas", "Tasks"),
    "QA_SECURITY.md": ("QA & Seguridad", "Review"),
    "DEPLOYMENT.md": ("Deployment", "Deploy"),
}


class AtlassianError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def _account_ready(ov):
    return settings.is_on("ATLASSIAN_SYNC", ov) and all(settings.value(k, ov) for k in COMMON_VARS)


def jira_enabled(ov=None):
    ov = settings.overrides() if ov is None else ov
    return _account_ready(ov) and settings.is_on("JIRA_SYNC", ov) and bool(settings.value("JIRA_PROJECT_KEY", ov))


def confluence_enabled(ov=None):
    ov = settings.overrides() if ov is None else ov
    return (
        _account_ready(ov)
        and settings.is_on("CONFLUENCE_SYNC", ov)
        and bool(settings.value("CONFLUENCE_SPACE_KEY", ov))
    )


def enabled():
    ov = settings.overrides()
    return jira_enabled(ov) or confluence_enabled(ov)


def config_from_env():
    ov = settings.overrides()
    v = lambda key: settings.value(key, ov)  # noqa: E731
    return {
        "url": v("ATLASSIAN_URL").rstrip("/"),
        "email": v("ATLASSIAN_EMAIL"),
        "token": v("ATLASSIAN_API_TOKEN"),
        "project_key": v("JIRA_PROJECT_KEY"),
        "issue_type": v("JIRA_STORY_ISSUE_TYPE") or "Story",
        "space_key": v("CONFLUENCE_SPACE_KEY"),
        "parent_page_id": v("CONFLUENCE_PARENT_PAGE_ID") or None,
        "jira": jira_enabled(ov),
        "confluence": confluence_enabled(ov),
        "child_pages": settings.is_on("CONFLUENCE_CHILD_PAGES", ov),
    }


# --------------------------------------------------------------------------
# Cliente HTTP
# --------------------------------------------------------------------------


def _ssl_context():
    # Una CA corporativa (proxy con inspección TLS) gana sobre certifi.
    ca_file = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if ca_file:
        return ssl.create_default_context(cafile=ca_file)
    # El Python de python.org en macOS no trae certificados raíz propios:
    # certifi (lo instala la cadena de LangChain) evita CERTIFICATE_VERIFY_FAILED.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class Client:
    """Cliente mínimo de la API REST de Atlassian Cloud (Jira v3 + Confluence v2)."""

    def __init__(self, url, email, token, timeout=30):
        self.url = url.rstrip("/")
        self._auth = base64.b64encode(f"{email}:{token}".encode()).decode()
        self._timeout = timeout
        self._ctx = _ssl_context()

    def request(self, method, path, body=None, params=None):
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Basic {self._auth}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout, context=self._ctx) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise AtlassianError(exc.code, exc.read().decode(errors="replace")[:500]) from None
        return json.loads(raw) if raw else None


# --------------------------------------------------------------------------
# Parseo de REQUIREMENTS.md
# --------------------------------------------------------------------------

_RF_HEAD = re.compile(r"^(RF-\d+)\b\s*[—–:.\-]*\s*(.*)$")
_CA_LINE = re.compile(r"^(CA-\d+(?:\.\d+)*)\s*[—–:.\-]*\s*(.*)$")
_SECTION_END = re.compile(
    r"^(alcance|fuera de alcance|supuestos|restricciones|notas|glosario|riesgos)\b", re.IGNORECASE
)


def _clean(line):
    """Quita el marcado de bloque (#, viñetas) y de énfasis de una línea."""
    text = line.strip()
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", text)
    return text.replace("**", "").replace("__", "").strip()


def parse_stories(markdown):
    """Extrae las historias RF-xx de REQUIREMENTS.md.

    Devuelve una lista de dicts `{id, title, narrative, criteria}`, donde
    `criteria` es una lista de `(ca_id, texto)`. Una historia termina en la
    siguiente RF-xx, en un encabezado markdown o en una sección tipo
    "Alcance"/"Fuera de alcance".
    """
    stories = []
    current = None
    excluded = False  # dentro de "Alcance", "Fuera de alcance", etc.
    for line in markdown.splitlines():
        stripped = line.strip()
        cleaned = _clean(line)
        is_heading = stripped.startswith("#")
        # Un título de sección puede venir como encabezado markdown o como
        # línea suelta corta ("Alcance"); una frase larga no cuenta.
        is_section = _SECTION_END.match(cleaned) and (is_heading or (len(cleaned) <= 40 and not cleaned.endswith(".")))
        head = _RF_HEAD.match(cleaned)
        if head and not excluded:
            current = {"id": head.group(1), "title": head.group(2).strip(), "narrative": [], "criteria": []}
            stories.append(current)
            continue
        if is_heading or is_section:
            current = None
            excluded = bool(is_section)
            continue
        if current is None or not cleaned:
            continue
        ca = _CA_LINE.match(cleaned)
        if ca:
            current["criteria"].append((ca.group(1), ca.group(2).strip()))
        else:
            current["narrative"].append(cleaned)

    # Mismo RF repetido (p. ej. mencionado dos veces): gana la primera versión.
    seen, unique = set(), []
    for story in stories:
        if story["id"] in seen:
            continue
        seen.add(story["id"])
        story["narrative"] = " ".join(story["narrative"]).strip()
        story["title"] = story["title"] or story["narrative"][:80] or story["id"]
        unique.append(story)
    return unique


# --------------------------------------------------------------------------
# Markdown -> formatos de Atlassian
# --------------------------------------------------------------------------

_INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _inline_storage(text):
    """Markdown en línea -> XHTML de Confluence (código, negrita, enlaces)."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        out.append(html.escape(text[pos : m.start()], quote=False))
        code, bold, link_text, link_url = m.groups()
        if code is not None:
            out.append(f"<code>{html.escape(code, quote=False)}</code>")
        elif bold is not None:
            out.append(f"<strong>{html.escape(bold, quote=False)}</strong>")
        else:
            out.append(f'<a href="{html.escape(link_url)}">{html.escape(link_text, quote=False)}</a>')
        pos = m.end()
    out.append(html.escape(text[pos:], quote=False))
    return "".join(out)


_LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
# Tablas estilo GitHub: fila de encabezado + separadora (|---|:---:|) + filas.
_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")


def _is_table_row(line):
    return "|" in line and bool(line.strip())


def _table_cells(line):
    """Celdas de una fila: sin los pipes de los bordes, respetando `\\|`."""
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", row)]


def _table_storage(header, rows):
    cols = max([len(header)] + [len(r) for r in rows])
    pad = lambda cells: cells + [""] * (cols - len(cells))  # noqa: E731
    head = "".join(f"<th>{_inline_storage(c)}</th>" for c in pad(header))
    body = "".join("<tr>" + "".join(f"<td>{_inline_storage(c)}</td>" for c in pad(r)) + "</tr>" for r in rows)
    return f"<table><tbody><tr>{head}</tr>{body}</tbody></table>"


def markdown_to_storage(markdown):
    """Convierte el markdown que producen los agentes a formato storage de
    Confluence: encabezados, párrafos, listas (anidadas), tablas, bloques de
    código, negrita, código en línea y enlaces. No pretende ser un parser completo."""
    out = []
    para = []
    lists = []  # pila de (sangría, etiqueta)
    code = None  # líneas del bloque ``` abierto

    def flush_para():
        if para:
            out.append("<p>" + _inline_storage(" ".join(para)) + "</p>")
            para.clear()

    def close_lists(min_indent=-1):
        while lists and lists[-1][0] > min_indent:
            out.append(f"</li></{lists.pop()[1]}>")

    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        if code is not None:
            if raw.strip().startswith("```"):
                body = "\n".join(code).replace("]]>", "]]]]><![CDATA[>")
                out.append(
                    '<ac:structured-macro ac:name="code"><ac:plain-text-body>'
                    f"<![CDATA[{body}]]></ac:plain-text-body></ac:structured-macro>"
                )
                code = None
            else:
                code.append(raw)
            continue
        line = raw.rstrip()
        if line.strip().startswith("```"):
            flush_para()
            close_lists()
            code = []
            continue
        if not line.strip():
            flush_para()
            close_lists()
            continue
        if _is_table_row(line) and i < len(lines) and _TABLE_SEP.match(lines[i].strip()):
            flush_para()
            close_lists()
            header = _table_cells(line)
            i += 1  # la separadora no se publica
            rows = []
            while i < len(lines) and _is_table_row(lines[i]):
                rows.append(_table_cells(lines[i]))
                i += 1
            out.append(_table_storage(header, rows))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if heading:
            flush_para()
            close_lists()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline_storage(heading.group(2))}</h{level}>")
            continue
        item = _LIST_ITEM.match(line)
        if item:
            flush_para()
            indent = len(item.group(1).replace("\t", "    "))
            tag = "ol" if item.group(2)[0].isdigit() else "ul"
            if not lists or indent > lists[-1][0]:
                out.append(f"<{tag}>")
                lists.append((indent, tag))
            else:
                close_lists(indent)
                if not lists:  # sangría menor que la primera lista
                    out.append(f"<{tag}>")
                    lists.append((indent, tag))
                else:
                    out.append("</li>")
            out.append("<li>" + _inline_storage(item.group(3)))
            continue
        close_lists()
        para.append(line.strip())

    if code is not None:  # bloque sin cerrar: se publica igual
        out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
    flush_para()
    close_lists()
    return "\n".join(out)


def _adf_text(text):
    """Texto con `código` -> nodos de texto ADF (Jira v3)."""
    nodes = []
    for i, part in enumerate(re.split(r"`([^`]+)`", text)):
        if not part:
            continue
        node = {"type": "text", "text": part}
        if i % 2 == 1:
            node["marks"] = [{"type": "code"}]
        nodes.append(node)
    return nodes or [{"type": "text", "text": " "}]


def story_to_adf(story, run_id):
    """Descripción de la Historia en Atlassian Document Format."""
    content = []
    if story["narrative"]:
        content.append({"type": "paragraph", "content": _adf_text(story["narrative"])})
    if story["criteria"]:
        content.append(
            {"type": "heading", "attrs": {"level": 3}, "content": [{"type": "text", "text": "Criterios de aceptación"}]}
        )
        content.append(
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": f"{ca_id}: ", "marks": [{"type": "strong"}]}]
                                + _adf_text(text),
                            }
                        ],
                    }
                    for ca_id, text in story["criteria"]
                ],
            }
        )
    content.append(
        {
            "type": "paragraph",
            "content": [
                {
                    "type": "text",
                    "text": f"Generado por el pipeline SDLC (Specify) en la corrida {run_id}.",
                    "marks": [{"type": "em"}],
                }
            ],
        }
    )
    return {"type": "doc", "version": 1, "content": content}


# --------------------------------------------------------------------------
# Jira
# --------------------------------------------------------------------------


def run_label(run_id):
    # Las etiquetas de Jira no admiten espacios; el run_id ya es un slug.
    return f"run-{run_id}"[:255]


def _jql_quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def workspace_label(workspace_id):
    return f"ws-{re.sub(r'[^A-Za-z0-9_-]+', '-', workspace_id)}"[:255]


def upsert_story(client, cfg, run_id, story, workspace_id=None):
    """Crea la Historia o actualiza la que ya exista para (run_id, RF-xx).
    Con workspace, la Historia lleva además la etiqueta `ws-<id>` para
    filtrar por proyecto. Devuelve `(key, created)`."""
    summary = f"{story['id']} — {story['title']}"[:250]
    description = story_to_adf(story, run_id)
    jql = (
        f"project = {_jql_quote(cfg['project_key'])} AND labels = {_jql_quote(run_label(run_id))} "
        f"AND labels = {_jql_quote(story['id'])}"
    )
    found = client.request(
        "POST", "/rest/api/3/search/jql", {"jql": jql, "fields": ["summary"], "maxResults": 1}
    )
    issues = (found or {}).get("issues") or []
    if issues:
        key = issues[0]["key"]
        client.request("PUT", f"/rest/api/3/issue/{key}", {"fields": {"summary": summary, "description": description}})
        return key, False
    created = client.request(
        "POST",
        "/rest/api/3/issue",
        {
            "fields": {
                "project": {"key": cfg["project_key"]},
                "issuetype": {"name": cfg["issue_type"]},
                "summary": summary,
                "description": description,
                "labels": [PIPELINE_LABEL, run_label(run_id), story["id"]]
                + ([workspace_label(workspace_id)] if workspace_id else []),
            }
        },
    )
    return created["key"], True


def link_issue_to_page(client, key, page_url, page_title):
    # Con `globalId`, Jira actualiza el enlace existente en vez de duplicarlo.
    client.request(
        "POST",
        f"/rest/api/3/issue/{key}/remotelink",
        {"globalId": page_url, "object": {"url": page_url, "title": page_title}},
    )


# --------------------------------------------------------------------------
# Confluence
# --------------------------------------------------------------------------


def page_title_for(run_id):
    return f"{run_id} — Requisitos"


def _issues_table(cfg, issues):
    if not issues:
        return ""
    rows = "".join(
        f'<tr><td><a href="{html.escape(i["url"])}">{html.escape(i["key"])}</a></td>'
        f"<td>{html.escape(i['rf'])}</td><td>{html.escape(i['title'], quote=False)}</td></tr>"
        for i in issues
    )
    return (
        f"<h2>Historias en Jira ({html.escape(cfg['project_key'])})</h2>"
        "<table><tbody><tr><th>Issue</th><th>Requisito</th><th>Historia</th></tr>"
        f"{rows}</tbody></table>"
    )


def _space(client, cfg):
    spaces = client.request("GET", "/wiki/api/v2/spaces", params={"keys": cfg["space_key"]})
    results = (spaces or {}).get("results") or []
    if not results:
        raise AtlassianError(404, f"no existe el espacio de Confluence '{cfg['space_key']}' o no hay acceso")
    return results[0]


def _intro(run_id, phase, requirement=None):
    extra = (
        f" Requerimiento original: <em>{html.escape(requirement, quote=False)}</em>" if requirement is not None else ""
    )
    return (
        '<ac:structured-macro ac:name="info"><ac:rich-text-body><p>'
        f"Generado por el pipeline SDLC (fase {phase}) en la corrida <code>{html.escape(run_id)}</code>.{extra}</p>"
        "</ac:rich-text-body></ac:structured-macro>"
    )


NO_WORKSPACE_TITLE = "Corridas sin workspace"


def group_title_for(workspace):
    if not workspace:
        return NO_WORKSPACE_TITLE
    # el id va en el título: Confluence exige títulos únicos por espacio y dos
    # workspaces pueden llamarse igual
    return f"Workspace — {workspace.get('name') or workspace['id']} ({workspace['id']})"


def ensure_group_page(client, cfg, space, workspace):
    """Página agrupadora del workspace (o de las corridas sin workspace):
    cuelga de la página padre configurada (o de la home) y lista sola sus
    corridas con la macro `children`. Se crea una vez; nunca se reescribe.
    Devuelve el id."""
    title = group_title_for(workspace)
    found = _find_page(client, space, title)
    if found:
        return found["id"]
    who = (
        f"el workspace <strong>{html.escape(workspace.get('name') or workspace['id'], quote=False)}</strong> "
        f"(<code>{html.escape(workspace['id'])}</code>)"
        if workspace
        else "las corridas que no pertenecen a ningún workspace"
    )
    value = (
        '<ac:structured-macro ac:name="info"><ac:rich-text-body><p>'
        f"Documentos que generó el pipeline SDLC para {who}. Cada corrida tiene su página de requisitos, "
        "con arquitectura, tareas, QA y deployment como subpáginas.</p></ac:rich-text-body></ac:structured-macro>"
        '<ac:structured-macro ac:name="children"><ac:parameter ac:name="all">false</ac:parameter>'
        '<ac:parameter ac:name="sort">creation</ac:parameter><ac:parameter ac:name="reverse">true</ac:parameter>'
        "</ac:structured-macro>"
    )
    page_id, _, _ = _upsert_storage_page(client, cfg, space, title, value, cfg["parent_page_id"])
    return page_id


def upsert_page(client, cfg, run_id, requirement, markdown, issues, workspace=None):
    """Crea o actualiza la página de requisitos de la corrida, dentro del
    agrupador de su workspace. Devuelve `(page_id, url, created)`."""
    space = _space(client, cfg)
    group_id = ensure_group_page(client, cfg, space, workspace)
    value = _intro(run_id, "Specify", requirement or "") + _issues_table(cfg, issues) + markdown_to_storage(markdown)
    return _upsert_storage_page(client, cfg, space, page_title_for(run_id), value, group_id)


def child_title_for(run_id, path):
    return f"{run_id} — {CHILD_DOCS[path][0]}"


def publish_document(run_id, path, markdown, parent_id=None, client=None, cfg=None, workspace=None):
    """Publica un documento de la corrida (ARCHITECTURE.md, QA_SECURITY.md…)
    como subpágina de la de requisitos. Si no se conoce el id de esa página
    (p. ej. se publica a mano), se la busca por título; si no existe, cuelga
    directamente del agrupador del workspace."""
    cfg = cfg or config_from_env()
    client = client or Client(cfg["url"], cfg["email"], cfg["token"])
    space = _space(client, cfg)
    if parent_id is None:
        found = _find_page(client, space, page_title_for(run_id))
        parent_id = found["id"] if found else ensure_group_page(client, cfg, space, workspace)
    title = child_title_for(run_id, path)
    value = _intro(run_id, CHILD_DOCS[path][1]) + markdown_to_storage(markdown)
    page_id, url, created = _upsert_storage_page(client, cfg, space, title, value, parent_id)
    return {"id": page_id, "title": title, "url": url, "created": created}


def _find_page(client, space, title):
    existing = client.request(
        "GET", "/wiki/api/v2/pages", params={"space-id": space["id"], "title": title, "status": "current"}
    )
    pages = (existing or {}).get("results") or []
    return pages[0] if pages else None


def _upsert_storage_page(client, cfg, space, title, value, parent_id):
    """Crea la página (colgando de `parent_id`, o de la home del espacio) o
    actualiza la existente con el mismo título. Devuelve `(page_id, url, created)`."""
    body = {"representation": "storage", "value": value}

    existing = client.request(
        "GET", "/wiki/api/v2/pages", params={"space-id": space["id"], "title": title, "status": "current"}
    )
    pages = (existing or {}).get("results") or []
    if pages:
        page = pages[0]
        version = ((page.get("version") or {}).get("number") or 1) + 1
        updated = client.request(
            "PUT",
            f"/wiki/api/v2/pages/{page['id']}",
            {
                "id": page["id"],
                "status": "current",
                "title": title,
                "body": body,
                "version": {"number": version, "message": "Actualizado por el pipeline SDLC"},
            },
        )
        return page["id"], _page_url(cfg, updated or page), False

    payload = {"spaceId": space["id"], "status": "current", "title": title, "body": body}
    parent = parent_id or space.get("homepageId")
    if parent:
        payload["parentId"] = str(parent)
    created = client.request("POST", "/wiki/api/v2/pages", payload)
    return created["id"], _page_url(cfg, created), True


def _page_url(cfg, page):
    webui = ((page or {}).get("_links") or {}).get("webui")
    if webui:
        return f"{cfg['url']}/wiki{webui}"
    return f"{cfg['url']}/wiki/pages/viewpage.action?pageId={page['id']}"


# --------------------------------------------------------------------------
# Probar conexión (panel de la ruedita) — solo lectura, no crea nada
# --------------------------------------------------------------------------


def _check(label, fn):
    try:
        ok, detail = fn()
    except AtlassianError as exc:
        hint = {401: "correo o token inválidos", 403: "sin permiso", 404: "no existe o no hay acceso"}.get(exc.status)
        ok, detail = False, f"HTTP {exc.status}" + (f" — {hint}" if hint else "")
    except Exception as exc:  # noqa: BLE001 - URL mal escrita, sin red...
        ok, detail = False, str(exc)[:200]
    return {"label": label, "ok": ok, "detail": detail}


def _missing_account(cfg):
    names = {"url": "URL del sitio", "email": "correo", "token": "ATLASSIAN_API_TOKEN en .env"}
    return [label for key, label in names.items() if not cfg[key]]


def check_jira(client=None, cfg=None):
    cfg = cfg or config_from_env()
    missing = _missing_account(cfg) + ([] if cfg["project_key"] else ["clave del proyecto"])
    if missing:
        return {"ok": False, "checks": [{"label": "Configuración", "ok": False, "detail": "falta: " + ", ".join(missing)}]}
    client = client or Client(cfg["url"], cfg["email"], cfg["token"])
    key = cfg["project_key"]

    def me():
        return True, "conectado como " + (client.request("GET", "/rest/api/3/myself") or {}).get("displayName", "?")

    def project():
        return True, (client.request("GET", f"/rest/api/3/project/{key}") or {}).get("name", key)

    def can_create():
        perms = client.request(
            "GET", "/rest/api/3/mypermissions", params={"projectKey": key, "permissions": "CREATE_ISSUES"}
        )
        have = (((perms or {}).get("permissions") or {}).get("CREATE_ISSUES") or {}).get("havePermission")
        return bool(have), "puede crear issues" if have else "la cuenta no puede crear issues en este proyecto"

    def issue_type():
        data = client.request("GET", f"/rest/api/3/issue/createmeta/{key}/issuetypes")
        names = [t.get("name", "") for t in (data or {}).get("issueTypes") or (data or {}).get("values") or []]
        ok = cfg["issue_type"].lower() in [n.lower() for n in names]
        return ok, f"'{cfg['issue_type']}' existe" if ok else f"'{cfg['issue_type']}' no existe; disponibles: {', '.join(names)}"

    checks = [_check("Cuenta", me)]
    if checks[0]["ok"]:
        checks.append(_check(f"Proyecto {key}", project))
        if checks[-1]["ok"]:
            checks += [_check("Permiso para crear", can_create), _check("Tipo de issue", issue_type)]
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def check_confluence(client=None, cfg=None):
    cfg = cfg or config_from_env()
    missing = _missing_account(cfg) + ([] if cfg["space_key"] else ["clave del espacio"])
    if missing:
        return {"ok": False, "checks": [{"label": "Configuración", "ok": False, "detail": "falta: " + ", ".join(missing)}]}
    client = client or Client(cfg["url"], cfg["email"], cfg["token"])

    def space():
        s = _space(client, cfg)
        return True, s.get("name") or cfg["space_key"]

    def parent():
        page = client.request("GET", f"/wiki/api/v2/pages/{cfg['parent_page_id']}")
        return True, (page or {}).get("title", cfg["parent_page_id"])

    checks = [_check(f"Espacio {cfg['space_key']}", space)]
    if cfg["parent_page_id"] and checks[0]["ok"]:
        checks.append(_check("Página padre", parent))
    checks.append({"label": "Escritura", "ok": True, "detail": "se verifica al publicar la primera página"})
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


# --------------------------------------------------------------------------
# Punto de entrada
# --------------------------------------------------------------------------


def sync_requirements(run_id, requirement, markdown, client=None, cfg=None, workspace=None):
    """Sincroniza REQUIREMENTS.md de una corrida. `workspace` (`{"id", "name"}`
    o `None`) decide el agrupador de Confluence y la etiqueta de Jira. Devuelve
    un resumen apto para el payload del evento `atlassian_sync`. Lanza
    excepción si algo falla."""
    cfg = cfg or config_from_env()
    client = client or Client(cfg["url"], cfg["email"], cfg["token"])
    workspace_id = workspace["id"] if workspace else None

    issues = []
    if cfg.get("jira", True):
        for story in parse_stories(markdown):
            key, created = upsert_story(client, cfg, run_id, story, workspace_id)
            issues.append(
                {"key": key, "rf": story["id"], "title": story["title"], "url": f"{cfg['url']}/browse/{key}", "created": created}
            )

    page = None
    if cfg.get("confluence", True):
        page_id, page_url, page_created = upsert_page(client, cfg, run_id, requirement, markdown, issues, workspace)
        title = page_title_for(run_id)
        page = {"id": page_id, "title": title, "url": page_url, "created": page_created}
        for issue in issues:
            link_issue_to_page(client, issue["key"], page_url, title)

    result = {"ok": True, "page": page, "issues": issues}
    if workspace_id and issues:
        # filtro de Jira con todas las Historias del workspace (todas sus corridas)
        jql = f"project = {_jql_quote(cfg['project_key'])} AND labels = {_jql_quote(workspace_label(workspace_id))}"
        result["workspace_issues_url"] = f"{cfg['url']}/issues/?jql=" + urllib.parse.quote(jql)
    return result


def make_listener(recorder, run_id, requirement, workspace=None):
    """Listener para `Recorder.add_listener`:
    - REQUIREMENTS.md (Specify) -> Historias en Jira + página de requisitos,
      evento `atlassian_sync`;
    - ARCHITECTURE/TASKS/QA_SECURITY/DEPLOYMENT.md -> subpágina de la de
      requisitos, evento `confluence_page`.
    Un fallo de Atlassian nunca rompe la corrida: se reporta en el evento y sigue."""
    state = {"page_id": None}

    def listener(event):
        if event["type"] != "artifact_created":
            return
        path = event["payload"].get("path")
        content = event["payload"].get("content", "")
        if path == SOURCE_ARTIFACT:
            try:
                payload = sync_requirements(run_id, requirement, content, workspace=workspace)
                state["page_id"] = (payload.get("page") or {}).get("id")
            except Exception as exc:  # noqa: BLE001 - red, permisos, validación de Jira...
                payload = {"ok": False, "error": str(exc)[:300]}
            recorder.emit("atlassian_sync", event.get("phase"), payload)
        elif path in CHILD_DOCS:
            try:
                cfg = config_from_env()
                if not (cfg["confluence"] and cfg["child_pages"]):
                    return
                page = publish_document(run_id, path, content, parent_id=state["page_id"], cfg=cfg, workspace=workspace)
                payload = {"ok": True, "document": path, "page": page}
            except Exception as exc:  # noqa: BLE001
                payload = {"ok": False, "document": path, "error": str(exc)[:300]}
            recorder.emit("confluence_page", event.get("phase"), payload)

    return listener


def _run_info(run_id):
    """(requerimiento, workspace) de una corrida pasada; ("", None) si no se encuentra."""
    try:
        from sdlc_agent.storage.db import DB_PATH, connect, get_project

        conn = connect(DB_PATH)
        try:
            row = conn.execute("SELECT requirement, project_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            return "", None
        project = get_project(row[1], db_path=DB_PATH) if row[1] else None
        return row[0] or "", ({"id": project["id"], "name": project["name"]} if project else None)
    except Exception:  # noqa: BLE001
        return "", None


def _main(argv):
    from sdlc_agent.config import env  # noqa: F401 - carga .env

    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    run_id = args[0]
    path = os.path.join(paths.ARTIFACTS_DIR, run_id, SOURCE_ARTIFACT)
    if not os.path.exists(path):
        print(f"No existe {path}")
        return 1
    with open(path, encoding="utf-8") as f:
        markdown = f.read()

    run_dir = os.path.dirname(path)
    children = [p for p in CHILD_DOCS if os.path.exists(os.path.join(run_dir, p))]
    requirement, workspace = _run_info(run_id)

    if "--dry-run" in argv:
        for s in parse_stories(markdown):
            print(f"{s['id']} — {s['title']}  ({len(s['criteria'])} criterios)")
        if workspace:
            print(f"Etiqueta de Jira: {workspace_label(workspace['id'])}")
        print(f"Agrupador: {group_title_for(workspace)}")
        print(f"Página: {page_title_for(run_id)}")
        for p in children:
            print(f"  └ subpágina: {child_title_for(run_id, p)}")
        return 0
    if not enabled():
        print("Integración apagada: faltan datos de la cuenta de Atlassian, del proyecto de Jira o del espacio de Confluence")
        return 1
    cfg = config_from_env()
    result = sync_requirements(run_id, requirement, markdown, cfg=cfg, workspace=workspace)
    if result["page"]:
        print(f"Confluence: {result['page']['url']} ({'creada' if result['page']['created'] else 'actualizada'})")
    for i in result["issues"]:
        print(f"Jira: {i['key']} {i['rf']} — {i['title']} ({'creada' if i['created'] else 'actualizada'}) {i['url']}")
    if result["page"] and cfg["child_pages"]:
        for p in children:
            with open(os.path.join(run_dir, p), encoding="utf-8") as f:
                page = publish_document(run_id, p, f.read(), parent_id=result["page"]["id"], cfg=cfg)
            print(f"  └ {page['title']}: {page['url']} ({'creada' if page['created'] else 'actualizada'})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
