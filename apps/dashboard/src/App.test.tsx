import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";

import { App } from "./App";
import { FakeEventSource } from "./realtime/fakeEventSource";
import type { MapAdapter } from "./features/map/mapAdapter";
import { useFleetStore } from "./store/fleetStore";

const operator = { id: "1", email: "op@example.com", role: "operator" };

function setup() {
  let loggedIn = false;
  const expireSession = () => {
    loggedIn = false;
  };
  const fetchMock = vi.fn(async (url: string) => {
    if (url === "/v1/auth/login") {
      loggedIn = true;
      return new Response(null, { status: 204 });
    }
    if (url === "/v1/auth/logout") {
      loggedIn = false;
      return new Response(null, { status: 204 });
    }
    if (url === "/v1/auth/me") {
      return loggedIn
        ? new Response(JSON.stringify(operator), { status: 200 })
        : new Response(null, { status: 401 });
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("EventSource", FakeEventSource);
  FakeEventSource.reset();
  useFleetStore.getState().reset();
  const adapter: MapAdapter = { setVehicles: vi.fn(), destroy: vi.fn() };
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App createMapAdapter={() => Promise.resolve(adapter)} />
    </QueryClientProvider>,
  );
  return { adapter, fetchMock, expireSession };
}

describe("App", () => {
  it("a session check that fails with 5xx shows the service as unavailable, not the login", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 503 })));
    vi.stubGlobal("EventSource", FakeEventSource);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <App createMapAdapter={() => Promise.resolve({ setVehicles: vi.fn(), destroy: vi.fn() })} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/Servicio no disponible/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Correo")).not.toBeInTheDocument();
  });

  it("F1: after login nothing is stored in localStorage or sessionStorage", async () => {
    setup();
    fireEvent.change(await screen.findByLabelText("Correo"), { target: { value: "op@example.com" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "s3cret" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("status")).toBeInTheDocument();
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("opens the stream only with a session and closes it on logout", async () => {
    setup();
    expect(await screen.findByLabelText("Correo")).toBeInTheDocument();
    expect(FakeEventSource.instances).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Correo"), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    fireEvent.click(await screen.findByRole("button", { name: "Salir" }));
    expect(await screen.findByLabelText("Correo")).toBeInTheDocument();
    expect(FakeEventSource.last.readyState).toBe(FakeEventSource.CLOSED);
  });

  it("pushes store vehicles to the map adapter", async () => {
    const { adapter } = setup();
    fireEvent.change(await screen.findByLabelText("Correo"), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await screen.findByRole("status");
    await vi.waitFor(() => expect(adapter.setVehicles).toHaveBeenCalled());
  });

  it("shows the login after the session is lost while the stream is open", async () => {
    const { expireSession } = setup();
    fireEvent.change(await screen.findByLabelText("Correo"), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await screen.findByRole("status");
    expireSession();
    // Zero jitter: the reconnect (and its session check) fires right away.
    vi.spyOn(Math, "random").mockReturnValue(0);
    act(() => FakeEventSource.last.failFatal());
    expect(await screen.findByLabelText("Correo")).toBeInTheDocument();
    expect(FakeEventSource.instances).toHaveLength(1);
  });
});
