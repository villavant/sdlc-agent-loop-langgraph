"""Publicación opcional en GitHub de una corrida que pasó todo el pipeline.

Cuando una corrida termina sin bloquearse (Review gate en PASA y, si hay
aprobación humana, aprobada), este módulo:
  1. crea el repo del workspace si no existe (uno por workspace, privado por
     defecto, con un commit inicial para tener rama base);
  2. sube los artefactos de la corrida en una rama `run/<run_id>`, en un
     único commit hecho con la Git Data API (sin `git` ni `gh` instalados);
  3. agrega `.github/workflows/tests.yml` para que GitHub Actions corra los
     tests generados (pytest y/o `npm test`), si la corrida trae tests;
  4. abre (o actualiza) un Pull Request contra la rama base, con el informe
     de QA como descripción: el agente propone, una persona mergea.

Habla directo con la API REST de GitHub usando `GITHUB_TOKEN`. Solo usa la
librería estándar (+ certifi, si está), igual que `atlassian_sync.py`.

Es idempotente por corrida: el repo sale del id del workspace y la rama del
run_id, así que volver a publicar la misma corrida actualiza la rama y el PR
existentes en vez de duplicarlos.

Si falta `GITHUB_TOKEN` (o GITHUB_SYNC=off), la integración queda apagada y
el pipeline funciona igual que siempre.

Uso manual, para publicar una corrida ya terminada:
    python github_publish.py <run_id> [--project <project_id>]
    python github_publish.py <run_id> --dry-run   # solo muestra lo que haría
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from sdlc_agent import paths
from sdlc_agent.config import integration_settings as settings

REQUIRED_VARS = ("GITHUB_TOKEN",)
DEFAULT_API_URL = "https://api.github.com"
DEFAULT_REPO_PREFIX = "cix-sdlc-"
NO_WORKSPACE_REPO = "sin-workspace"
WORKFLOW_PATH = ".github/workflows/tests.yml"
# GitHub corta el cuerpo de un PR en 65536 caracteres.
_PR_BODY_LIMIT = 60000


class GitHubError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


def enabled():
    ov = settings.overrides()
    return settings.is_on("GITHUB_SYNC", ov) and all(settings.value(k, ov) for k in REQUIRED_VARS)


def config_from_env():
    """Configuración efectiva: panel de la ruedita > .env > default (el token, solo .env)."""
    ov = settings.overrides()
    return {
        "api_url": (settings.value("GITHUB_API_URL", ov) or DEFAULT_API_URL).rstrip("/"),
        "token": settings.value("GITHUB_TOKEN", ov),
        "owner": settings.value("GITHUB_OWNER", ov) or None,
        "repo_prefix": settings.value("GITHUB_REPO_PREFIX", ov) or DEFAULT_REPO_PREFIX,
        "private": settings.is_on("GITHUB_REPO_PRIVATE", ov),
        "ci": settings.is_on("GITHUB_CI_WORKFLOW", ov),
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
    """Cliente mínimo de la API REST de GitHub (v2022-11-28)."""

    # Crear un repo o un árbol grande puede tardar más de 30 s en responder
    # aunque GitHub ya lo haya hecho: se espera más y se reintenta. Reintentar
    # es seguro porque cada paso de `publish_run` tolera que el anterior ya
    # haya ocurrido (repo o PR existente -> 422 -> se busca el existente).
    RETRY_DELAYS = (2, 5)

    def __init__(self, api_url, token, timeout=60):
        self.api_url = api_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._ctx = _ssl_context()

    def request(self, method, path, body=None, params=None):
        for delay in self.RETRY_DELAYS + (None,):
            try:
                return self._request_once(method, path, body, params)
            except GitHubError as exc:
                transient = exc.status == 0 or exc.status >= 500
                if not transient or delay is None:
                    raise
            time.sleep(delay)

    def _request_once(self, method, path, body=None, params=None):
        url = self.api_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "sdlc-agent-loop",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout, context=self._ctx) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise GitHubError(exc.code, exc.read().decode(errors="replace")[:500]) from None
        except (TimeoutError, urllib.error.URLError) as exc:
            # status 0 = sin respuesta (timeout, DNS, conexión cortada)
            raise GitHubError(0, f"{method} {path} sin respuesta de GitHub: {getattr(exc, 'reason', exc)}") from None
        return json.loads(raw) if raw else None


# --------------------------------------------------------------------------
# Nombres y contenido
# --------------------------------------------------------------------------


def repo_name_for(project_id, prefix=DEFAULT_REPO_PREFIX):
    """Un repo por workspace; las corridas sin workspace comparten uno."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", project_id or NO_WORKSPACE_REPO).strip("-.") or NO_WORKSPACE_REPO
    return (prefix + base)[:100]


def branch_for(run_id):
    return f"run/{run_id}"


def _is_python_test(path):
    name = os.path.basename(path)
    return path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def workflow_for(files):
    """`.github/workflows/tests.yml` según lo que trae la corrida, o `None`
    si no hay nada que testear. Python corre igual que el sandbox del
    harness (`python -m pytest` desde la raíz, que queda en sys.path)."""
    jobs = []
    if any(_is_python_test(p) for p in files):
        install = "pip install pytest"
        if "requirements.txt" in files:
            install += " && pip install -r requirements.txt"
        jobs.append(
            "  pytest:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - uses: actions/setup-python@v5\n"
            "        with:\n"
            '          python-version: "3.12"\n'
            f"      - run: {install}\n"
            "      - run: python -m pytest -q\n"
        )
    if "package.json" in files:
        jobs.append(
            "  npm-test:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - uses: actions/setup-node@v4\n"
            "        with:\n"
            '          node-version: "20"\n'
            "      - run: npm install\n"
            "      - run: npm test --if-present\n"
        )
    if not jobs:
        return None
    return (
        "# Generado por el pipeline SDLC (sdlc-agent-loop-langgraph).\n"
        "name: tests\n"
        "on:\n"
        "  pull_request:\n"
        "  push:\n"
        "    branches: [main]\n"
        "jobs:\n" + "\n".join(jobs)
    )


def pr_body(run_id, requirement, files, qa_report, gate_override=None):
    listing = "\n".join(f"- `{p}`" for p in sorted(files))
    warning = (
        "> [!WARNING]\n> **Override humano del Review gate.** QA bloqueó esta corrida y una persona aceptó el "
        f"riesgo para dejarla pasar. Justificación: {gate_override}\n> Revisá los hallazgos abiertos de QA "
        "(abajo) antes de mergear.\n\n"
        if gate_override
        else ""
    )
    gate = "fue **forzado por una persona** (override)" if gate_override else "dio **PASA**"
    body = warning + (
        "Generado por el pipeline SDLC (Specify → Plan → Tasks → Implement → Review) "
        f"en la corrida `{run_id}`. El Review gate {gate}; falta revisión humana antes de mergear.\n\n"
        f"### Requerimiento\n\n> {requirement or '(sin requerimiento)'}\n\n"
        f"### Archivos\n\n{listing}\n"
    )
    if qa_report:
        body += f"\n### Informe de QA & Seguridad\n\n{qa_report}\n"
    if len(body) > _PR_BODY_LIMIT:
        body = body[:_PR_BODY_LIMIT] + "\n\n…(recortado; ver QA_SECURITY.md en la rama)"
    return body


# --------------------------------------------------------------------------
# GitHub
# --------------------------------------------------------------------------


def _retry(fn, attempts=4, delay=1.5):
    """Un repo recién creado tarda unos segundos en tener su rama base."""
    for i in range(attempts):
        try:
            return fn()
        except GitHubError as exc:
            if exc.status not in (404, 409) or i == attempts - 1:
                raise
            time.sleep(delay)


def ensure_repo(client, cfg, login, name, requirement):
    """Devuelve `(repo, created)`; crea el repo con commit inicial si no existe."""
    owner = cfg["owner"] or login
    try:
        return client.request("GET", f"/repos/{owner}/{name}"), False
    except GitHubError as exc:
        if exc.status != 404:
            raise
    payload = {
        "name": name,
        "private": cfg["private"],
        "auto_init": True,
        "description": f"Generado por el pipeline SDLC — {requirement or name}"[:350],
    }
    path = "/user/repos" if owner.lower() == login.lower() else f"/orgs/{owner}/repos"
    try:
        return client.request("POST", path, payload), True
    except GitHubError as exc:
        if exc.status == 422:
            # ya existe: lo creó un intento anterior que no llegó a responder
            return _retry(lambda: client.request("GET", f"/repos/{owner}/{name}")), True
        if exc.status != 403:
            raise
        raise GitHubError(
            403,
            f"el token no puede crear el repo '{owner}/{name}'. Editá el token en "
            "github.com/settings/personal-access-tokens y dale Administration: Read and write "
            "(además de Contents, Pull requests y Workflows), o creá ese repo a mano (con un "
            "README) y volvé a intentar.",
        ) from None


def commit_files(client, full_name, base_branch, branch, files, message):
    """Un commit con todos los archivos sobre la rama base, apuntado por
    `branch` (se crea o se mueve). Devuelve el sha del commit."""
    ref = _retry(lambda: client.request("GET", f"/repos/{full_name}/git/ref/heads/{base_branch}"))
    base_sha = ref["object"]["sha"]
    base_commit = client.request("GET", f"/repos/{full_name}/git/commits/{base_sha}")
    tree = client.request(
        "POST",
        f"/repos/{full_name}/git/trees",
        {
            "base_tree": base_commit["tree"]["sha"],
            "tree": [
                {"path": path, "mode": "100644", "type": "blob", "content": content}
                for path, content in sorted(files.items())
            ],
        },
    )
    commit = client.request(
        "POST",
        f"/repos/{full_name}/git/commits",
        {"message": message, "tree": tree["sha"], "parents": [base_sha]},
    )
    try:
        client.request("POST", f"/repos/{full_name}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    except GitHubError as exc:
        if exc.status != 422:  # 422 = la rama ya existe: se republica la corrida
            raise
        client.request("PATCH", f"/repos/{full_name}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": True})
    return commit["sha"]


def upsert_pr(client, full_name, owner, base_branch, branch, title, body):
    """Devuelve `(pr, created)`."""
    def find_open():
        found = client.request(
            "GET", f"/repos/{full_name}/pulls", params={"head": f"{owner}:{branch}", "state": "open"}
        )
        return found[0] if found else None

    pr = find_open()
    if pr:
        client.request("PATCH", f"/repos/{full_name}/pulls/{pr['number']}", {"title": title, "body": body})
        return pr, False
    try:
        pr = client.request(
            "POST", f"/repos/{full_name}/pulls", {"title": title, "head": branch, "base": base_branch, "body": body}
        )
    except GitHubError as exc:
        pr = find_open() if exc.status == 422 else None  # lo abrió un intento que no llegó a responder
        if pr is None:
            raise
    return pr, True


# --------------------------------------------------------------------------
# Probar conexión (panel de la ruedita) — no crea nada
# --------------------------------------------------------------------------


def check_connection(client=None, cfg=None):
    """Verifica token, dueño y permiso para crear repos sin crear ninguno:
    pide crear un repo con nombre vacío — GitHub responde 422 (nombre
    inválido) si el token puede crear repos, y 403 si no."""
    cfg = cfg or config_from_env()
    if not cfg["token"]:
        return {"ok": False, "checks": [{"label": "Token", "ok": False, "detail": "falta GITHUB_TOKEN en .env"}]}
    client = client or Client(cfg["api_url"], cfg["token"], timeout=20)
    checks = []

    def add(label, ok, detail):
        checks.append({"label": label, "ok": ok, "detail": detail})
        return ok

    try:
        login = client.request("GET", "/user")["login"]
    except GitHubError as exc:
        add("Token", False, "token inválido o vencido" if exc.status == 401 else str(exc)[:200])
        return {"ok": False, "checks": checks}
    add("Token", True, f"conectado como {login}")

    owner = cfg["owner"] or login
    create_path = "/user/repos"
    if owner.lower() != login.lower():
        try:
            info = client.request("GET", f"/users/{owner}")
        except GitHubError as exc:
            add("Dueño", False, f"'{owner}' no existe" if exc.status == 404 else str(exc)[:200])
            return {"ok": False, "checks": checks}
        if info.get("type") != "Organization":
            add("Dueño", False, f"'{owner}' es otro usuario: los repos solo se pueden crear en tu cuenta ({login}) o en una organización")
            return {"ok": False, "checks": checks}
        create_path = f"/orgs/{owner}/repos"
    add("Dueño", True, f"los repos se crean en {owner}")

    try:
        client.request("POST", create_path, {"name": ""})
        add("Crear repos", True, "permitido")
    except GitHubError as exc:
        if exc.status == 422:
            add("Crear repos", True, "permitido")
        elif exc.status == 403:
            add("Crear repos", False, "el token no tiene Administration: Read and write (o no tiene acceso a todos los repos)")
        else:
            add("Crear repos", False, str(exc)[:200])
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


# --------------------------------------------------------------------------
# Punto de entrada
# --------------------------------------------------------------------------


def publish_run(run_id, requirement, files, project_id=None, client=None, cfg=None, gate_override=None):
    """Publica los artefactos de una corrida como PR. Devuelve un resumen apto
    para el payload del evento `github_publish`. Lanza excepción si algo falla."""
    if not files:
        raise ValueError("la corrida no tiene artefactos para publicar")
    cfg = cfg or config_from_env()
    client = client or Client(cfg["api_url"], cfg["token"])

    files = dict(files)
    ci = False
    if cfg["ci"] and WORKFLOW_PATH not in files:
        workflow = workflow_for(files)
        if workflow:
            files[WORKFLOW_PATH] = workflow
            ci = True

    login = client.request("GET", "/user")["login"]
    repo, repo_created = ensure_repo(client, cfg, login, repo_name_for(project_id, cfg["repo_prefix"]), requirement)
    full_name = repo["full_name"]
    owner = repo["owner"]["login"]
    base_branch = repo.get("default_branch") or "main"
    branch = branch_for(run_id)

    title = f"{'[OVERRIDE] ' if gate_override else ''}[SDLC] {requirement or run_id}"[:120]
    sha = commit_files(client, full_name, base_branch, branch, files, f"{title}\n\nCorrida {run_id}")
    pr, pr_created = upsert_pr(
        client, full_name, owner, base_branch, branch, title,
        pr_body(run_id, requirement, files, files.get("QA_SECURITY.md"), gate_override),
    )

    return {
        "ok": True,
        "repo": {"full_name": full_name, "url": repo["html_url"], "created": repo_created, "private": repo.get("private")},
        "branch": branch,
        "commit": sha,
        "pr": {"number": pr["number"], "url": pr["html_url"], "created": pr_created},
        "files": len(files),
        "ci": ci,
    }


def _read_artifacts(run_dir):
    files = {}
    for root, _, names in os.walk(run_dir):
        for name in names:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, run_dir).replace(os.sep, "/")
            if "node_modules/" in rel or rel.startswith("."):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    files[rel] = f.read()
            except (UnicodeDecodeError, OSError):
                continue  # binarios: los agentes solo generan texto
    return files


def _run_info(run_id):
    """(requerimiento, project_id) de una corrida pasada, o ("", None)."""
    try:
        from sdlc_agent.storage.db import DB_PATH, connect

        conn = connect(DB_PATH)
        try:
            row = conn.execute("SELECT requirement, project_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        finally:
            conn.close()
        return (row[0] or "", row[1]) if row else ("", None)
    except Exception:  # noqa: BLE001
        return "", None


def _main(argv):
    from sdlc_agent.config import env  # noqa: F401 - carga .env

    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    run_id = args[0]
    run_dir = os.path.join(paths.ARTIFACTS_DIR, run_id)
    if not os.path.isdir(run_dir):
        print(f"No existe {run_dir}")
        return 1
    requirement, project_id = _run_info(run_id)
    if "--project" in argv:
        i = argv.index("--project")
        project_id = argv[i + 1] if i + 1 < len(argv) else project_id
    files = _read_artifacts(run_dir)

    if "--dry-run" in argv:
        prefix = settings.value("GITHUB_REPO_PREFIX") or DEFAULT_REPO_PREFIX
        print(f"Repo: {repo_name_for(project_id, prefix)}  ·  rama: {branch_for(run_id)}")
        for p in sorted(files):
            print(f"  {p}")
        if workflow_for(files):
            print(f"  {WORKFLOW_PATH} (CI)")
        return 0
    if not enabled():
        print("Integración apagada: falta GITHUB_TOKEN en .env o GITHUB_SYNC=off")
        return 1
    result = publish_run(run_id, requirement, files, project_id=project_id)
    print(f"Repo: {result['repo']['url']} ({'creado' if result['repo']['created'] else 'existente'})")
    print(f"PR:   {result['pr']['url']} ({'abierto' if result['pr']['created'] else 'actualizado'})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
