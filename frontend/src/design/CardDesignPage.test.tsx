// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { CardDesignPage } from "./CardDesignPage";

afterEach(cleanup);

const title = "The Long Road Home";
const initial = {
  target: { title, kind: "film" },
  current_design: {
    revision: 1,
    design: { template: "borderless", template_version: 1, crop: "fill" },
    printed: false,
    has_artwork: true,
  },
};

function choice(label: string) {
  return screen.getByLabelText<HTMLSelectElement>(label);
}

function saveButton() {
  return screen.getByRole<HTMLButtonElement>("button", { name: "Save design" });
}

test("loads an older revision and saves the selected preset, crop and font together", async () => {
  const writes: object[] = [];
  let card = initial;
  const request = vi.fn<typeof fetch>(async (url, options) => {
    if (options?.method === "POST") {
      expect(url).toBe("/api/v1/cards/12/design-revisions");
      expect(new Headers(options.headers).get("X-Beepcorn-Request")).toBe("1");
      expect(options.credentials).toBe("same-origin");
      const design = JSON.parse(String(options.body));
      writes.push(design);
      const current_design = { revision: 2, design, printed: false, has_artwork: true };
      card = { ...card, current_design };
      return Response.json(current_design, { status: 201 });
    }
    expect(url).toBe("/api/v1/cards/12");
    return Response.json(card);
  });
  const first = render(<CardDesignPage cardId="12" request={request} />);

  expect((await screen.findByLabelText<HTMLSelectElement>("Template")).value).toBe("borderless");
  expect(choice("Title font").value).toBe("fredoka");
  expect(saveButton().disabled).toBe(true);
  fireEvent.change(choice("Template"), { target: { value: "branded" } });
  fireEvent.change(choice("Artwork crop"), { target: { value: "fit" } });
  fireEvent.change(choice("Title font"), { target: { value: "dm-sans" } });
  const preview = screen.getByRole("figure", { name: "Card preview" });
  expect(preview.dataset).toMatchObject({ template: "branded", crop: "fit", font: "dm-sans" });
  expect(preview.querySelector("img[src^='/api/']")?.getAttribute("src")).toBe(
    "/api/v1/cards/12/design-revisions/1/artwork",
  );
  fireEvent.click(saveButton());

  expect(await screen.findByText("Design saved.")).toBeTruthy();
  expect(saveButton().disabled).toBe(true);
  expect(preview.querySelector("img[src^='/api/']")?.getAttribute("src")).toBe(
    "/api/v1/cards/12/design-revisions/2/artwork",
  );
  expect(writes).toEqual([{ template: "branded", template_version: 1, crop: "fit", font: "dm-sans" }]);

  first.unmount();
  render(<CardDesignPage cardId="12" request={request} />);
  expect((await screen.findByLabelText<HTMLSelectElement>("Template")).value).toBe("branded");
  expect(choice("Artwork crop").value).toBe("fit");
  expect(choice("Title font").value).toBe("dm-sans");
});

test("offers a load retry and keeps the draft available after a failed save", async () => {
  let loadAttempts = 0;
  const request = vi.fn<typeof fetch>(async (_, options) => {
    if (options?.method === "POST" || ++loadAttempts === 1) {
      return Response.json({ detail: "Private fixture details" }, { status: 503 });
    }
    return Response.json(initial);
  });
  render(<CardDesignPage cardId="12" request={request} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  fireEvent.change(await screen.findByLabelText("Template"), { target: { value: "framed" } });
  fireEvent.click(saveButton());

  expect(await screen.findByText("Could not save the design. Try again.")).toBeTruthy();
  expect(choice("Template").value).toBe("framed");
  expect(saveButton().disabled).toBe(false);
  expect(screen.queryByText("Private fixture details")).toBeNull();
});

test("aborts pending reads and displays the new card when its route changes", async () => {
  const request = vi.fn<typeof fetch>(async (url) => {
    if (url === "/api/v1/cards/12") return new Promise<Response>(() => {});
    return Response.json({
      ...initial,
      current_design: { ...initial.current_design, design: { ...initial.current_design.design, template: "framed" } },
    });
  });
  const { rerender } = render(<CardDesignPage cardId="12" request={request} />);
  const oldSignal = request.mock.calls[0]?.[1]?.signal;
  rerender(<CardDesignPage cardId="13" request={request} />);
  expect(oldSignal?.aborted).toBe(true);
  expect((await screen.findByLabelText<HTMLSelectElement>("Template")).value).toBe("framed");
});

test("saving artwork updates the snapshot without losing an unsaved layout", async () => {
  const option = "a".repeat(64);
  const request = vi.fn<typeof fetch>(async (url) => {
    if (String(url).endsWith("/plex-artwork")) return Response.json([{ id: option, selected: true }]);
    if (String(url).endsWith(option)) {
      return Response.json({ ...initial.current_design, revision: 2 }, { status: 201 });
    }
    return Response.json(initial);
  });
  render(<CardDesignPage cardId="12" request={request} />);
  fireEvent.change(await screen.findByLabelText("Title font"), { target: { value: "dm-sans" } });
  fireEvent.click(screen.getByRole("button", { name: "Load Plex posters" }));
  fireEvent.click(await screen.findByRole("button", { name: "Save artwork" }));
  expect(await screen.findByText("Artwork saved.")).toBeTruthy();
  expect(choice("Title font").value).toBe("dm-sans");
  expect(saveButton().disabled).toBe(false);
  expect(screen.getByRole("figure", { name: "Card preview" }).querySelector("img")?.getAttribute("src"))
    .toBe("/api/v1/cards/12/design-revisions/2/artwork");
});
