---
nombre: Chat visual en un solo HTML
roles: developer
resumen: ui/index.html vanilla que consume /chat/stream con fetch + ReadableStream, guarda session_id en sessionStorage y muestra "pensando" y errores.
---
```html
<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Asistente</title>
<style>
  body{font:15px system-ui,sans-serif;margin:0;background:#f2f8ff;color:#1b2430}
  main{max-width:720px;margin:0 auto;height:100vh;display:flex;flex-direction:column;padding:16px;box-sizing:border-box}
  #log{flex:1;overflow:auto;display:flex;flex-direction:column;gap:8px}
  .msg{padding:10px 12px;border-radius:10px;max-width:80%;white-space:pre-wrap}
  .user{align-self:flex-end;background:#002a8d;color:#fff}.bot{align-self:flex-start;background:#fff;border:1px solid #d7e0ee}
  .err{color:#b42318}form{display:flex;gap:8px;margin-top:12px}
  input{flex:1;padding:10px;border:1px solid #c8d3e6;border-radius:8px}button{padding:10px 16px;border:0;border-radius:8px;background:#ff7800;color:#fff}
</style></head>
<body><main>
  <div id="log" aria-live="polite"></div>
  <form id="f"><input id="q" placeholder="Escribí tu consulta…" maxlength="2000" autocomplete="off" required><button>Enviar</button></form>
</main>
<script>
const log = document.getElementById("log"), form = document.getElementById("f"), q = document.getElementById("q");
let sid; try { sid = sessionStorage.getItem("sid") || crypto.randomUUID(); sessionStorage.setItem("sid", sid); } catch { sid = crypto.randomUUID(); }
function add(cls, text) { const d = document.createElement("div"); d.className = "msg " + cls; d.textContent = text; log.appendChild(d); log.scrollTop = log.scrollHeight; return d; }
form.onsubmit = async (e) => {
  e.preventDefault(); const message = q.value.trim(); if (!message) return;
  q.value = ""; add("user", message); const bot = add("bot", "pensando…"); let text = "";
  try {
    const res = await fetch("/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: sid, message }) });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); const parts = buf.split("\n\n"); buf = parts.pop();
      for (const p of parts) { const data = JSON.parse(p.replace(/^data: /, ""));
        if (data.error) throw new Error(data.error); if (data.token) { text += data.token; bot.textContent = text; } }
    }
  } catch (err) { bot.classList.add("err"); bot.textContent = "No se pudo responder: " + err.message; }
};
</script></body></html>
```
