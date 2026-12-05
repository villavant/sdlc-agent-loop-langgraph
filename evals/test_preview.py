"""Vista previa de una corrida: detección del tipo de app, página
autocontenida (sin fetch, con CSP sandbox) y tests en el sandbox."""

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import preview  # noqa: E402


def _write(root, files):
    for rel, content in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


def _payload(html):
    raw = re.search(r'<script type="application/json" id="__preview_data">(.*?)</script>', html, re.S).group(1)
    return json.loads(raw.replace("<\\/", "</"))


def test_react_with_main_is_detected_and_embedded(tmp_path):
    _write(tmp_path, {
        "src/main.jsx": "import { createRoot } from 'react-dom/client';\nimport App from './App';\ncreateRoot(document.getElementById('root')).render(<App />);",
        "src/App.jsx": "export default function App() { return <h1>Hola</h1>; }",
        "src/index.css": "@tailwind base;",
        "src/App.test.jsx": "test('x', () => {});",
        "REQUIREMENTS.md": "# RF",
        "node_modules/react/index.js": "no se embebe",
    })
    info = preview.detect(str(tmp_path))
    assert (info["kind"], info["entry"], info["auto_mount"]) == ("react", "src/main.jsx", False)
    assert info["tests"] == ["src/App.test.jsx"]

    html = preview.render_page(str(tmp_path), info)
    data = _payload(html)
    assert data["entry"] == "src/main.jsx" and "src/App.jsx" in data["files"]
    assert not any(p.startswith("node_modules") for p in data["files"])
    assert preview.TAILWIND_URL in html  # @tailwind en el css


def test_react_without_main_mounts_app(tmp_path):
    _write(tmp_path, {"src/App.jsx": "export default () => <p>ok</p>;", "src/utils.js": "export const x = 1;"})
    info = preview.detect(str(tmp_path))
    assert (info["kind"], info["entry"], info["auto_mount"]) == ("react", "src/App.jsx", True)


def test_embedded_files_cannot_close_the_script_tag(tmp_path):
    _write(tmp_path, {"src/App.jsx": "export default () => <div>{'</script><script>alert(1)</script>'}</div>;"})
    html = preview.render_page(str(tmp_path))
    data_block = re.search(r'id="__preview_data">(.*?)</script>', html, re.S).group(1)
    assert "</script" not in data_block
    assert "</script>" in _payload(html)["files"]["src/App.jsx"]


def test_vite_import_meta_is_shimmed_for_the_function_runtime(tmp_path):
    _write(tmp_path, {"src/App.jsx": "export default () => <p>{import.meta.env.VITE_API_URL}</p>;"})
    html = preview.render_page(str(tmp_path))
    # los módulos corren con `new Function`, donde `import.meta` es un SyntaxError
    assert 'replace(/\\bimport\\.meta\\b/g, "__import_meta")' in html
    assert '"process", "__import_meta"' in html and "var IMPORT_META" in html


def test_pages_ship_an_in_memory_storage_for_the_sandbox(tmp_path):
    # el origen opaco del sandbox hace que localStorage lance SecurityError
    _write(tmp_path / "react", {"src/App.jsx": "export default () => <p>{localStorage.getItem('x')}</p>;"})
    react = preview.render_page(str(tmp_path / "react"))
    assert preview.STORAGE_SHIM in react
    assert react.index(preview.STORAGE_SHIM) < react.index("__preview_data")

    _write(tmp_path / "web", {"index.html": "<html><head><title>x</title></head><body><script>1</script></body></html>"})
    static = preview.render_page(str(tmp_path / "web"))
    assert static.index(preview.STORAGE_SHIM) < static.index("<title>")


def test_static_html_inlines_local_assets(tmp_path):
    _write(tmp_path, {
        "index.html": '<html><head><link rel="stylesheet" href="style.css"></head><body><script src="app.js"></script></body></html>',
        "style.css": "body{color:red}",
        "app.js": "document.body.dataset.ok = 1;",
    })
    info = preview.detect(str(tmp_path))
    assert info["kind"] == "html"
    html = preview.render_page(str(tmp_path), info)
    assert "<style>body{color:red}</style>" in html and "dataset.ok" in html


def test_python_run_and_docs_only(tmp_path):
    _write(tmp_path, {"calc.py": "def suma(a, b):\n    return a + b\n", "tests/test_calc.py": "from calc import suma\n\ndef test_suma():\n    assert suma(1, 2) == 3\n"})
    info = preview.detect(str(tmp_path))
    assert (info["kind"], info["entry"]) == ("python", "calc.py")
    assert set(preview.test_files(str(tmp_path))) == {"calc.py", "tests/test_calc.py"}

    docs = tmp_path / "docs"
    _write(docs, {"REQUIREMENTS.md": "# RF"})
    assert preview.detect(str(docs))["kind"] == "none"


@pytest.fixture
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from sdlc_agent.api.main import app
    from sdlc_agent.api.routers import runs

    monkeypatch.setattr(runs, "ARTIFACTS_DIR", str(tmp_path))
    _write(tmp_path / "r1", {"calc.py": "def suma(a, b):\n    return a + b\n", "test_calc.py": "from calc import suma\n\ndef test_suma():\n    assert suma(2, 2) == 4\n"})
    return TestClient(app)


def test_api_serves_sandboxed_page_and_runs_tests(client):
    info = client.get("/api/runs/r1/preview").json()
    assert info["kind"] == "python" and info["can_run_tests"] is True

    page = client.get("/api/runs/r1/preview/page")
    assert page.status_code == 200 and "sandbox allow-scripts" in page.headers["content-security-policy"]
    assert "allow-same-origin" not in page.headers["content-security-policy"]

    result = client.post("/api/runs/r1/preview/tests").json()
    assert result["ran"] and result["passed"]
    assert client.get("/api/runs/..%2F..%2Fetc/preview").status_code in (400, 404)
