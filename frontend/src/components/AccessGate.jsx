import { useEffect, useState } from "react";
import { KeyRound } from "lucide-react";
import { getAccess, login, LOGIN_REQUIRED_EVENT } from "../api";
import { Card } from "./ui/card";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

// Instancia compartida (SHARED_MODE=1 en el servidor): antes de mostrar nada
// se pide el código de acceso que da quien facilita el taller. Sin modo
// compartido, deja pasar directo.
export default function AccessGate({ children }) {
  const [access, setAccess] = useState(null); // null = consultando
  const [code, setCode] = useState("");
  const [error, setError] = useState(null);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    getAccess()
      .then(setAccess)
      .catch(() => setAccess({ shared: false, authenticated: true }));
    const relock = () => setAccess({ shared: true, authenticated: false });
    window.addEventListener(LOGIN_REQUIRED_EVENT, relock);
    return () => window.removeEventListener(LOGIN_REQUIRED_EVENT, relock);
  }, []);

  if (!access) return null;
  if (access.authenticated) return children;

  async function submit(e) {
    e.preventDefault();
    setSending(true);
    setError(null);
    const { ok, data } = await login(code.trim());
    setSending(false);
    if (ok) setAccess({ shared: true, authenticated: true });
    else setError(data.error || "no se pudo validar el código");
  }

  return (
    <div className="flex flex-1 items-center justify-center bg-background p-6">
      <Card className="w-full max-w-[380px]">
        <form onSubmit={submit} className="flex flex-col gap-3">
          <h1 className="m-0 flex items-center gap-2 text-base font-extrabold text-accent">
            <KeyRound className="size-4" /> SDLC Agent Loop
          </h1>
          <p className="m-0 text-[12.5px] text-muted-foreground">
            Esta instancia es compartida. Ingresa el código de acceso que te dio quien facilita el taller.
          </p>
          <Input
            type="password"
            autoFocus
            placeholder="Código de acceso"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          {error && <span className="text-[11.5px] text-err">{error}</span>}
          <Button type="submit" variant="cta" disabled={sending || !code.trim()}>
            Entrar
          </Button>
        </form>
      </Card>
    </div>
  );
}
