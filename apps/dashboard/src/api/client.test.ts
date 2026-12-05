import { apiFetch } from "./client";

describe("apiFetch", () => {
  it("sends credentials: include to relative /v1 paths", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("/v1/auth/me");
    expect(fetchMock).toHaveBeenCalledWith("/v1/auth/me", expect.objectContaining({ credentials: "include" }));
  });

  it.each(["https://evil.example/v1/x", "//evil.example/v1/x", "/other", "v1/x"])(
    "refuses %s",
    async (path) => {
      const fetchMock = vi.fn();
      vi.stubGlobal("fetch", fetchMock);
      await expect(apiFetch(path)).rejects.toThrow();
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );
});
