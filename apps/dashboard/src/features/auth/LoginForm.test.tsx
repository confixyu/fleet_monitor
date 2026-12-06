import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { LoginForm } from "./LoginForm";

describe("LoginForm", () => {
  it("posts to the relative login route with credentials", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const onSuccess = vi.fn();
    render(<LoginForm onSuccess={onSuccess} />);
    fireEvent.change(screen.getByLabelText("Correo"), { target: { value: "op@example.com" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "s3cret" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/v1/auth/login");
    expect(init.credentials).toBe("include");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ email: "op@example.com", password: "s3cret" });
  });

  it("shows a generic error on 401 and does not call onSuccess", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
    const onSuccess = vi.fn();
    render(<LoginForm onSuccess={onSuccess} />);
    fireEvent.change(screen.getByLabelText("Correo"), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Credenciales inválidas");
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it("reports an unavailable service, not bad credentials, on a 5xx", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 502 })));
    render(<LoginForm onSuccess={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Correo"), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Servicio no disponible");
    expect(alert).not.toHaveTextContent("Credenciales inválidas");
  });
});
