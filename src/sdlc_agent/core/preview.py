"""Vista previa de lo que implementó una corrida: en vez de solo listar los
artefactos, mostrar la app funcionando.

- **React** (lo más común): sin build ni npm. La página trae los archivos de
  la corrida embebidos, los transpila en el navegador con Babel standalone y
  los ejecuta con un `require` mínimo; React y cualquier otro paquete se
  cargan de esm.sh. Necesita internet (igual que el LLM).
- **HTML estático**: el `index.html` con sus `.css`/`.js` locales en línea.
- **Python**: no hay página; el dashboard ofrece correr los tests en el
  sandbox del harness (`harness/sandbox.py`).

La página se sirve con `Content-Security-Policy: sandbox allow-scripts ...`
(sin `allow-same-origin`): el código generado por el LLM corre en un origen
opaco y no puede llamar a la API del dashboard, ni en el iframe ni si se
abre en otra pestaña. Por eso los archivos van embebidos y no se piden por
fetch.

Sin dependencias de LangChain, para que el modo replay siga arrancando sin
esos paquetes.
"""

import json
import os
import re

# Carpetas que no son parte de lo que generó el LLM (o son pesadas).
_IGNORED_DIRS = {"node_modules", ".git", "__pycache__", "dist", "build", ".venv", "preview", ".pytest_cache"}
_WEB_EXTS = (".jsx", ".tsx", ".js", ".ts", ".mjs", ".css", ".json", ".html", ".svg")
_SCRIPT_EXTS = (".jsx", ".tsx", ".js", ".ts", ".mjs")
_MAX_FILE_BYTES = 300_000
_MAX_TOTAL_BYTES = 3_000_000
_ENTRY_RE = re.compile(r"createRoot\s*\(|ReactDOM\.render\s*\(|\bhydrateRoot\s*\(")
_REACT_RE = re.compile(r"""from\s+['"]react(-dom)?(/[\w-]+)?['"]|require\(\s*['"]react['"]\s*\)""")
_TEST_RE = re.compile(r"(\.test\.|\.spec\.|__tests__/|(^|/)tests?/)")

REACT_VERSION = "18.3.1"
BABEL_URL = "https://unpkg.com/@babel/standalone@7.26.4/babel.min.js"
TAILWIND_URL = "https://cdn.tailwindcss.com/3.4.16"

CSP = "sandbox allow-scripts allow-forms allow-modals allow-popups"

# En el origen opaco del sandbox, tocar localStorage/sessionStorage lanza SecurityError.
# Si están bloqueados se reemplazan por uno en memoria (no persiste al recargar).
STORAGE_SHIM = """(function () {
  function memory() {
    var d = Object.create(null);
    var s = {
      getItem: function (k) { k = String(k); return k in d ? d[k] : null; },
      setItem: function (k, v) { d[String(k)] = String(v); },
      removeItem: function (k) { delete d[String(k)]; },
      clear: function () { d = Object.create(null); },
      key: function (i) { var ks = Object.keys(d); return i < ks.length ? ks[i] : null; }
    };
    Object.defineProperty(s, "length", { get: function () { return Object.keys(d).length; } });
    return s;
  }
  ["localStorage", "sessionStorage"].forEach(function (name) {
    try { void window[name]; } catch (e) {
      try { Object.defineProperty(window, name, { configurable: true, value: memory() }); } catch (_) {}
    }
  });
})();"""


def _with_storage_shim(html):
    tag = f"<script>{STORAGE_SHIM}</script>"
    m = re.search(r"<head[^>]*>", html, re.I)
    return html[: m.end()] + tag + html[m.end():] if m else tag + html


def _walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            yield os.path.relpath(full, root).replace(os.sep, "/"), full


def _read(full):
    try:
        if os.path.getsize(full) > _MAX_FILE_BYTES:
            return None
        with open(full, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _is_test(path):
    return bool(_TEST_RE.search(path))


def detect(root):
    """Qué se puede previsualizar de la carpeta de una corrida: `{"kind":
    "react" | "html" | "python" | "none", "entry", "auto_mount", "files",
    "tests", "notes"}`."""
    info = {"kind": "none", "entry": None, "auto_mount": False, "files": [], "tests": [], "notes": []}
    if not root or not os.path.isdir(root):
        info["notes"].append("La corrida no tiene carpeta de artefactos.")
        return info

    paths = [rel for rel, _ in _walk(root)]
    info["files"] = paths
    scripts = [p for p in paths if p.endswith(_SCRIPT_EXTS) and not _is_test(p)]
    py = [p for p in paths if p.endswith(".py")]
    info["tests"] = [p for p in paths if _is_test(p) or os.path.basename(p).startswith("test_")]

    react_files = [
        p for p in scripts
        if p.endswith((".jsx", ".tsx")) or _REACT_RE.search(_read(os.path.join(root, p)) or "")
    ]
    if react_files:
        info["kind"] = "react"
        entries = [p for p in react_files if _ENTRY_RE.search(_read(os.path.join(root, p)) or "")]
        entries.sort(key=lambda p: (not p.startswith("src/"), len(p)))
        if entries:
            info["entry"] = entries[0]
        else:
            apps = [p for p in react_files if re.search(r"(^|/)App\.(jsx|tsx|js|ts)$", p)]
            apps.sort(key=lambda p: (not p.startswith("src/"), len(p)))
            info["entry"] = apps[0] if apps else sorted(react_files, key=len)[0]
            info["auto_mount"] = True
            info["notes"].append(f"No hay un main que monte la app: se monta el export default de {info['entry']}.")
        return info

    html = [p for p in paths if p.endswith(".html")]
    if html:
        info["kind"] = "html"
        info["entry"] = next((p for p in html if os.path.basename(p) == "index.html"), html[0])
        return info

    if py:
        info["kind"] = "python"
        info["entry"] = next((p for p in py if os.path.basename(p) in ("main.py", "app.py", "cli.py")), py[0])
        if not info["tests"]:
            info["notes"].append("No hay archivos de test para correr.")
        return info

    info["notes"].append("Esta corrida no generó código ejecutable (solo documentos).")
    return info


def test_files(root):
    """`{ruta: contenido}` de lo que necesita pytest para correr los tests de
    una corrida (código Python y archivos de config/datos chicos)."""
    files = {}
    for rel, full in _walk(root):
        if rel.endswith((".py", ".txt", ".toml", ".cfg", ".ini", ".json", ".csv")):
            content = _read(full)
            if content is not None:
                files[rel] = content
    return files


def _web_files(root):
    files, total = {}, 0
    for rel, full in _walk(root):
        if not rel.endswith(_WEB_EXTS):
            continue
        content = _read(full)
        if content is None:
            continue
        total += len(content)
        if total > _MAX_TOTAL_BYTES:
            break
        files[rel] = content
    return files


def _uses_tailwind(root, files):
    if any(re.match(r"tailwind\.config\.\w+$", os.path.basename(p)) for p in os.listdir(root)):
        return True
    return any(p.endswith(".css") and ("@tailwind" in c or '@import "tailwindcss"' in c) for p, c in files.items())


def _dependencies(root):
    """Versiones de `package.json` (si el LLM lo generó), para pedirle a
    esm.sh las mismas."""
    content = _read(os.path.join(root, "package.json")) if os.path.isfile(os.path.join(root, "package.json")) else None
    try:
        data = json.loads(content) if content else {}
    except json.JSONDecodeError:
        return {}
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    return {k: v for k, v in deps.items() if isinstance(v, str) and k not in ("react", "react-dom")}


def _json_for_script(value):
    # Dentro de <script> un "</script>" literal cortaría el bloque.
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _message_page(title, text):
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font:14px system-ui,sans-serif;color:#334;background:#f6f7fb;margin:0;display:grid;place-items:center;height:100vh}}
div{{max-width:460px;text-align:center;padding:24px}}</style></head><body><div><strong>{title}</strong><p>{text}</p></div></body></html>"""


def render_page(root, info=None):
    """HTML autocontenido de la vista previa (ver docstring del módulo)."""
    info = info or detect(root)
    if info["kind"] == "react":
        return _react_page(root, info)
    if info["kind"] == "html":
        return _html_page(root, info["entry"])
    return _message_page(
        "Sin vista previa web",
        " ".join(info["notes"]) or "Esta corrida no generó una interfaz web. Mirá los artefactos y los tests.",
    )


def _html_page(root, entry):
    base = os.path.dirname(entry)
    html = _read(os.path.join(root, entry)) or ""

    def local(href):
        if re.match(r"^(https?:)?//|^data:", href):
            return None
        path = os.path.normpath(os.path.join(base, href.lstrip("/"))).replace(os.sep, "/")
        full = os.path.realpath(os.path.join(root, path))
        if os.path.commonpath([os.path.realpath(root), full]) != os.path.realpath(root) or not os.path.isfile(full):
            return None
        return _read(full)

    def inline_css(m):
        css = local(m.group(1))
        return f"<style>{css}</style>" if css is not None else m.group(0)

    def inline_js(m):
        js = local(m.group(2))
        if js is None:
            return m.group(0)
        js = js.replace("</script", "<\\/script")
        return f"<script{m.group(1)}{m.group(3)}>{js}</script>"

    html = re.sub(r"""<link\b[^>]*?href=["']([^"']+\.css)["'][^>]*>""", inline_css, html)
    html = re.sub(r"""<script\b([^>]*?)\s+src=["']([^"']+)["']([^>]*)>\s*</script>""", inline_js, html)
    return _with_storage_shim(html)


def _react_page(root, info):
    files = _web_files(root)
    tailwind = _uses_tailwind(root, files)
    entry_src = files.get(info["entry"], "")
    mount_ids = sorted(set(re.findall(r"""getElementById\(\s*['"]([\w-]+)['"]\s*\)""", entry_src)) | {"root"})
    payload = {
        "files": files,
        "entry": info["entry"],
        "autoMount": info["auto_mount"],
        "react": REACT_VERSION,
        "deps": _dependencies(root),
    }
    tailwind_tag = f'<script src="{TAILWIND_URL}"></script>' if tailwind else ""
    mounts = "".join(f'<div id="{i}"></div>' for i in mount_ids)
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vista previa</title>
<script>{STORAGE_SHIM}</script>
{tailwind_tag}
<style>
  #__preview_error{{display:none;position:fixed;inset:auto 12px 12px 12px;z-index:2147483647;max-height:45vh;overflow:auto;
    background:#fff5f5;color:#8a1c1c;border:1px solid #f1b5b5;border-radius:8px;padding:10px 12px;
    font:12px/1.45 ui-monospace,Menlo,monospace;white-space:pre-wrap;box-shadow:0 6px 24px rgba(0,0,0,.12)}}
  #__preview_loading{{position:fixed;inset:0;display:grid;place-items:center;font:13px system-ui,sans-serif;color:#667}}
</style>
</head>
<body>
{mounts}
<div id="__preview_loading">Cargando vista previa…</div>
<pre id="__preview_error"></pre>
<script type="application/json" id="__preview_data">{_json_for_script(payload)}</script>
<script src="{BABEL_URL}"></script>
<script>
(function () {{
  var data = JSON.parse(document.getElementById("__preview_data").textContent);
  var files = data.files;
  var errorBox = document.getElementById("__preview_error");
  function showError(msg) {{
    var loading = document.getElementById("__preview_loading");
    if (loading) loading.remove();
    errorBox.style.display = "block";
    errorBox.textContent += (errorBox.textContent ? "\\n\\n" : "") + msg;
  }}
  window.addEventListener("error", function (e) {{ showError(String(e.error && e.error.stack || e.message)); }});
  window.addEventListener("unhandledrejection", function (e) {{ showError(String(e.reason && e.reason.stack || e.reason)); }});
  if (!window.Babel) {{ showError("No se pudo cargar Babel desde el CDN (¿sin internet o con proxy?)."); return; }}

  var EXTS = ["", ".jsx", ".tsx", ".js", ".ts", ".mjs", ".json", "/index.jsx", "/index.tsx", "/index.js", "/index.ts"];
  function normalize(path) {{
    var out = [];
    path.split("/").forEach(function (part) {{
      if (!part || part === ".") return;
      if (part === "..") out.pop(); else out.push(part);
    }});
    return out.join("/");
  }}
  function dirname(path) {{ var i = path.lastIndexOf("/"); return i < 0 ? "" : path.slice(0, i); }}
  function resolveLocal(spec, from) {{
    var base;
    if (spec.indexOf("@/") === 0) base = "src/" + spec.slice(2);
    else if (spec.charAt(0) === "/") base = spec.slice(1);
    else base = (dirname(from) ? dirname(from) + "/" : "") + spec;
    base = normalize(base);
    for (var i = 0; i < EXTS.length; i++) if (files.hasOwnProperty(base + EXTS[i])) return base + EXTS[i];
    return null;
  }}
  function isLocal(spec) {{ return /^(\\.|\\/|@\\/)/.test(spec); }}
  function pkgName(spec) {{ var p = spec.split("/"); return spec.charAt(0) === "@" ? p.slice(0, 2).join("/") : p[0]; }}
  function esmUrl(spec) {{
    var name = pkgName(spec), sub = spec.slice(name.length), r = data.react;
    if (name === "react" || name === "react-dom") return "https://esm.sh/" + name + "@" + r + sub;
    var version = data.deps[name] ? "@" + data.deps[name].replace(/^[~^]/, "") : "";
    return "https://esm.sh/" + name + version + sub + "?deps=react@" + r + ",react-dom@" + r;
  }}

  var compiled = {{}};
  var IMPORT_META = {{ url: location.href, env: {{ MODE: "development", DEV: true, PROD: false, SSR: false, BASE_URL: "/" }} }};
  function compile(path) {{
    if (compiled[path]) return compiled[path];
    var out = Babel.transform(files[path], {{
      filename: path,
      sourceType: "module",
      presets: [
        ["env", {{ modules: "commonjs", targets: {{ chrome: "100" }} }}],
        ["react", {{ runtime: "automatic" }}],
        ["typescript", {{ isTSX: true, allExtensions: true }}]
      ]
    }}).code;
    // new Function no es un módulo: import.meta (Vite) se reemplaza por un shim.
    out = out.replace(/\\bimport\\.meta\\b/g, "__import_meta");
    return (compiled[path] = out);
  }}

  // Recolecta los paquetes externos que usa el grafo de imports desde el entry.
  function collect(path, seen, bare) {{
    if (seen[path]) return;
    seen[path] = true;
    if (!/\\.(jsx|tsx|js|ts|mjs)$/.test(path)) return;
    var code = compile(path), re = /require\\("([^"]+)"\\)/g, m;
    while ((m = re.exec(code))) {{
      var spec = m[1];
      if (isLocal(spec)) {{ var r = resolveLocal(spec, path); if (r) collect(r, seen, bare); }}
      else bare[spec] = true;
    }}
  }}

  var external = {{}}, cache = {{}}, tailwindOn = {str(tailwind).lower()};
  function addStyle(css, path) {{
    if (tailwindOn) css = css.replace(/@tailwind[^;]*;|@import\\s+["']tailwindcss[^;]*;/g, "");
    var style = document.createElement("style");
    style.setAttribute("data-file", path);
    style.textContent = css;
    document.head.appendChild(style);
  }}
  function load(path) {{
    if (cache[path]) return cache[path].exports;
    var module = {{ exports: {{}} }};
    cache[path] = module;
    if (/\\.css$/.test(path)) {{ addStyle(files[path], path); return module.exports; }}
    if (/\\.json$/.test(path)) {{ module.exports = JSON.parse(files[path]); return module.exports; }}
    if (/\\.svg$/.test(path)) {{
      module.exports = {{ __esModule: true, default: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(files[path]) }};
      return module.exports;
    }}
    var fn = new Function("require", "module", "exports", "process", "__import_meta", compile(path) + "\\n//# sourceURL=" + path);
    fn(function (spec) {{ return requireFrom(spec, path); }}, module, module.exports, {{ env: {{ NODE_ENV: "development" }} }}, IMPORT_META);
    return module.exports;
  }}
  function requireFrom(spec, from) {{
    if (isLocal(spec)) {{
      var r = resolveLocal(spec, from);
      if (r) return load(r);
      if (/\\.(css|scss|svg|png|jpe?g|gif|webp)$/.test(spec)) return {{}};
      throw new Error("No se encontró " + spec + " (importado desde " + from + ")");
    }}
    if (external.hasOwnProperty(spec)) return external[spec];
    throw new Error("Paquete no cargado: " + spec);
  }}

  async function main() {{
    var bare = {{}};
    collect(data.entry, {{}}, bare);
    if (data.autoMount) {{ bare["react"] = true; bare["react-dom/client"] = true; }}
    await Promise.all(Object.keys(bare).map(async function (spec) {{
      try {{
        var ns = await import(esmUrl(spec));
        // Namespace ESM -> objeto CommonJS que entiende el interop de Babel.
        external[spec] = Object.assign({{ __esModule: true }}, ns);
        // La URL real del iframe (/api/runs/.../preview/page) no matchea
        // ninguna ruta de la app: el router arranca en "/" en memoria.
        if ((spec === "react-router-dom" || spec === "react-router") && ns.MemoryRouter) {{
          external[spec].BrowserRouter = ns.MemoryRouter;
        }}
      }} catch (err) {{
        throw new Error("No se pudo cargar el paquete '" + spec + "' desde esm.sh: " + err.message);
      }}
    }}));
    var loading = document.getElementById("__preview_loading");
    if (loading) loading.remove();
    var entryExports = load(data.entry);
    if (data.autoMount) {{
      var App = entryExports.default || Object.keys(entryExports).map(function (k) {{ return entryExports[k]; }}).find(function (v) {{ return typeof v === "function"; }});
      if (!App) throw new Error(data.entry + " no exporta un componente para montar.");
      var React = external["react"], client = external["react-dom/client"];
      client.createRoot(document.getElementById("root")).render(React.createElement(App));
    }}
  }}
  main().catch(function (err) {{ showError(String(err && err.stack || err)); }});
}})();
</script>
</body>
</html>
"""
