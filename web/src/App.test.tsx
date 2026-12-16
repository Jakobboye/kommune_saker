import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("does not sync the source when it only renders", async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      const path = String(input);
      if (path.startsWith("api/boards")) {
        return new Response("[]", {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("[]", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    expect(await screen.findByText("Ingen lokale møter ennå")).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([input]) => String(input) === "api/sync"),
    ).toBe(false);
  });

  it("syncs only after the user selects update", async () => {
    const fetchMock = vi.fn(async (input: string | URL | Request) => {
      if (String(input) === "api/sync") {
        return new Response(
          JSON.stringify({
            year: 2027,
            imported: 1,
            updated: 0,
            skipped: 0,
            completed_at: "2026-12-16T21:00:00+01:00",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("[]", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();

    render(<App />);
    await screen.findByText("Ingen lokale møter ennå");
    await user.click(screen.getByRole("button", { name: "Oppdater møter" }));

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([input]) => String(input) === "api/sync"),
      ).toBe(true),
    );
  });
});

