import { render, screen } from "@testing-library/react";

import type { ConnectionState } from "../../api/types";
import { ConnectionIndicator } from "./ConnectionIndicator";

describe("ConnectionIndicator", () => {
  it.each<[ConnectionState, string]>([
    ["connecting", "Conectando"],
    ["connected", "Conectado"],
    ["reconnecting", "Reconectando"],
    ["down", "Caído"],
  ])("shows %s", (state, label) => {
    render(<ConnectionIndicator state={state} />);
    expect(screen.getByRole("status")).toHaveTextContent(label);
    expect(screen.getByRole("status")).toHaveAttribute("data-state", state);
  });
});
