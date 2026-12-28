// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { CardArtworkControls, type ArtworkRevision } from "./CardArtworkControls";

const path = "cards/12";
const posterPath = `/api/v1/${path}/plex-artwork`;
const activeId = "a".repeat(64);
const alternateId = "b".repeat(64);
const designRevision: ArtworkRevision = {
  revision: 5,
  printed: false,
  design: { template: "framed", template_version: 1, crop: "fit", font: "dm-sans" },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderControls(request: typeof fetch) {
  const onBusy = vi.fn();
  const onPreview = vi.fn();
  const onSaved = vi.fn();
  render(<CardArtworkControls path={path} request={request} disabled={false}
    onBusy={onBusy} onPreview={onPreview} onSaved={onSaved} />);
  return { onBusy, onPreview, onSaved };
}

test("previews the active Plex poster before saving the chosen alternative", async () => {
  const request = vi.fn<typeof fetch>(async (_, options) => options?.method === "POST"
    ? Response.json(designRevision, { status: 201 })
    : Response.json([{ id: alternateId, selected: false }, { id: activeId, selected: true }]));
  const { onBusy, onPreview, onSaved } = renderControls(request);
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Load Plex posters" }));

  const picker = await screen.findByLabelText<HTMLSelectElement>("Plex poster");
  expect(picker.value).toBe(activeId);
  expect(onPreview).toHaveBeenLastCalledWith(`${posterPath}/${activeId}`);
  fireEvent.change(picker, { target: { value: alternateId } });
  expect(onPreview).toHaveBeenLastCalledWith(`${posterPath}/${alternateId}`);
  expect(request).toHaveBeenCalledTimes(1);
  expect(onSaved).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Save artwork" }));
  expect(await screen.findByText("Artwork saved.")).toBeTruthy();
  expect(request).toHaveBeenLastCalledWith(`${posterPath}/${alternateId}`, expect.objectContaining({
    method: "POST",
    mode: "same-origin",
    credentials: "same-origin",
    headers: { "X-Beepcorn-Request": "1" },
  }));
  expect(onSaved).toHaveBeenCalledWith(designRevision);
  expect(onPreview).toHaveBeenLastCalledWith(undefined);
  expect(onBusy.mock.calls).toEqual([[true], [false], [true], [false]]);
});

test("keeps an upload available after save failure and restores the saved preview on cancellation", async () => {
  const createObjectURL = vi.fn(() => "blob:artwork-preview");
  const revokeObjectURL = vi.fn();
  vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL, revokeObjectURL }));
  const request = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ detail: "Private fixture details" }, { status: 503 }))
    .mockResolvedValueOnce(Response.json(designRevision, { status: 201 }));
  const { onPreview, onSaved } = renderControls(request);
  const file = new File(["fixture"], "artwork.png", { type: "image/png" });
  const picker = screen.getByLabelText("Artwork file");
  const selectFile = () => fireEvent.change(picker, { target: { files: [file] } });

  selectFile();
  expect(onPreview).toHaveBeenLastCalledWith("blob:artwork-preview");
  fireEvent.click(screen.getByRole("button", { name: "Cancel preview" }));
  expect(onPreview).toHaveBeenLastCalledWith(undefined);
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:artwork-preview");
  expect(request).not.toHaveBeenCalled();

  selectFile();
  fireEvent.click(screen.getByRole("button", { name: "Save artwork" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByText("Selected file artwork.png")).toBeTruthy();
  expect(screen.queryByText("Private fixture details")).toBeNull();
  expect(onSaved).not.toHaveBeenCalled();
  expect(onPreview).toHaveBeenLastCalledWith("blob:artwork-preview");

  fireEvent.click(screen.getByRole("button", { name: "Save artwork" }));
  expect(await screen.findByText("Artwork saved.")).toBeTruthy();
  expect(request).toHaveBeenLastCalledWith(`/api/v1/${path}/artwork`, expect.objectContaining({
    method: "POST",
    mode: "same-origin",
    credentials: "same-origin",
    headers: { "X-Beepcorn-Request": "1" },
    body: file,
  }));
  expect(onSaved).toHaveBeenCalledWith(designRevision);
  expect(revokeObjectURL).toHaveBeenCalledTimes(2);
});

test("offers an upload after an empty Plex response and rejects invalid local files", async () => {
  const request = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({}, { status: 502 }))
    .mockResolvedValueOnce(Response.json([]));
  renderControls(request);
  const load = screen.getByRole("button", { name: "Load Plex posters" });
  fireEvent.click(load);
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(load);
  expect(await screen.findByText(/Plex has no posters/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save artwork" })).toBeNull();

  const file = new File(["fixture"], "artwork.svg", { type: "image/svg+xml" });
  fireEvent.change(screen.getByLabelText("Artwork file"), { target: { files: [file] } });
  expect(screen.getByRole("alert").textContent).toContain("PNG, JPEG or WebP");
  expect(screen.queryByRole("button", { name: "Save artwork" })).toBeNull();
  expect(request).toHaveBeenCalledTimes(2);
});
