import { useState, type FormEvent } from "react";

import { ApiError, login } from "../../api/client";

const GENERIC_ERROR = "Credenciales inválidas";
const RATE_LIMITED = "Demasiados intentos, espera un minuto";
const NETWORK_ERROR = "No se pudo conectar con el servidor";
const UNAVAILABLE = "Servicio no disponible, intenta de nuevo en unos segundos";

// Only a 401 means wrong credentials; any other failure is the service, not the operator.
function loginErrorText(status: number): string {
  if (status === 401) return GENERIC_ERROR;
  if (status === 429) return RATE_LIMITED;
  return UNAVAILABLE;
}

export function LoginForm({ onSuccess }: { onSuccess: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      onSuccess();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(loginErrorText(err.status));
      } else {
        setError(NETWORK_ERROR);
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="login" onSubmit={(e) => void submit(e)}>
      <h1>Fleet Monitor</h1>
      <label>
        Correo
        <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>
        Contraseña
        <input
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {error ? <p role="alert">{error}</p> : null}
      <button type="submit" disabled={busy}>
        Entrar
      </button>
    </form>
  );
}
