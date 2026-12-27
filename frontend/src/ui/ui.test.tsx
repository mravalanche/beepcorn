// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import {
  ActivityList,
  ActivityRow,
  AppShell,
  Button,
  CheckboxField,
  Dialog,
  MediaCard,
  MediaGrid,
  SelectField,
  StepFlow,
  TextField,
  Toast,
} from ".";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test("shell marks the active navigation page and exposes the source and skip links", () => {
  render(<AppShell activePath="/settings/readers"><h1>Reader settings</h1></AppShell>);

  const navigation = within(screen.getByRole("navigation", { name: "Main" }));
  expect(navigation.getByRole("link", { name: "Settings" }).getAttribute("aria-current")).toBe("page");
  expect(navigation.getByRole("link", { name: "Library" }).hasAttribute("aria-current")).toBe(false);
  expect(screen.getByRole("link", { name: "Source code" }).getAttribute("href")).toBe("/source");
  expect(screen.getByRole("link", { name: "Skip to content" }).getAttribute("href")).toBe(
    `#${screen.getByRole("main").id}`
  );
  expect(screen.getByRole("link", { name: "Beepcorn home" }).getAttribute("href")).toBe("/");
});

test("individual card routes keep Cards selected", () => {
  render(<AppShell activePath="/cards/42"><h1>Card details</h1></AppShell>);
  expect(screen.getByRole("link", { name: "Cards" }).getAttribute("aria-current")).toBe("page");
});

test("the sign-in shell still shows the source link without the main navigation", () => {
  render(
    <AppShell activePath="/sign-in" showNavigation={false}>
      <StepFlow title="Sign in">
        <TextField label="Password" type="password" />
      </StepFlow>
    </AppShell>,
  );
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
  expect(screen.getByLabelText("Password").getAttribute("type")).toBe("password");
  const footer = within(screen.getByRole("contentinfo"));
  expect(footer.getByRole("link", { name: "Source code" }).getAttribute("href")).toBe("/source");
});

test("fields preserve native labels, messages, and input semantics", () => {
  render(
    <>
      <p id="instructions">Use a local host.</p>
      <TextField
        label="Address"
        hint="For example, livingroom.local"
        error="Enter a valid address"
        aria-describedby="instructions"
      />
      <SelectField label="Mode" defaultValue="both">
        <option value="both">Playback and programming</option>
      </SelectField>
      <CheckboxField label="Resume films" defaultChecked />
      <Button>Check address</Button>
    </>,
  );
  const address = screen.getByRole("textbox", { name: "Address" });
  const describedBy = address.getAttribute("aria-describedby")?.split(" ");
  expect(describedBy?.map((id) => document.getElementById(id)?.textContent)).toEqual([
    "Use a local host.",
    "For example, livingroom.local",
    "Enter a valid address",
  ]);
  expect(address.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByRole("alert").textContent).toBe("Enter a valid address");
  expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Mode" }).value).toBe("both");
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Resume films" }).checked).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Check address" }).type).toBe("button");
});

test("dialog has an accessible title and forwards keyboard cancel to the owner", () => {
  const onClose = vi.fn();
  const content = (open: boolean) => (
    <Dialog title="Remove card?" open={open} onClose={onClose}>Review the card.</Dialog>
  );
  const { container, rerender } = render(content(false));
  const element = container.querySelector("dialog")!;
  // The browser takes care of modality and focus. jsdom only reflects the open attribute.
  Object.assign(element, {
    showModal: () => { element.open = true; },
    close: () => { element.open = false; },
  });
  rerender(content(true));
  const dialog = screen.getByRole("dialog", { name: "Remove card?" });
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(onClose).toHaveBeenCalledTimes(1);

  rerender(content(false));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("multi-step pages identify the current step independently of styling", () => {
  render(
    <StepFlow title="Set up Beepcorn" currentStep={1} steps={["Access", "Media", "Readers"]}>
      <TextField label="Server" />
    </StepFlow>,
  );
  const list = within(screen.getByRole("list", { name: "Steps" }));
  expect(list.getByText("Media").getAttribute("aria-current")).toBe("step");
  expect(list.getByText("Readers").hasAttribute("aria-current")).toBe(false);
});

test("media and activity states are labelled independently from their colours", () => {
  render(
    <>
      <MediaGrid>
        <MediaCard title="Orbit" href="/cards/1" poster={{ src: "/broken.jpg", alt: "Orange rocket" }}
          status={{ label: "Needs pairing", tone: "pending" }} />
      </MediaGrid>
      <ActivityList>
        <ActivityRow title="Connection lost" timestamp="2026-12-26T19:30:00Z" timeLabel="19:30"
          status={{ label: "Failed", tone: "error" }} />
      </ActivityList>
    </>,
  );
  fireEvent.error(screen.getByRole("img", { name: "Orange rocket" }));
  expect(screen.getByText("No poster")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Orbit" }).getAttribute("href")).toBe("/cards/1");
  expect(screen.getByText("Needs pairing")).toBeTruthy();
  expect(within(screen.getByRole("list", { name: "Activity entries" })).getByText("Failed")).toBeTruthy();
});

test("toast announces feedback and lets the user dismiss it", () => {
  const dismiss = vi.fn();
  render(<Toast onDismiss={dismiss} tone="ready">Reader saved.</Toast>);
  expect(screen.getByRole("status").textContent).toBe("Reader saved.");
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(dismiss).toHaveBeenCalledTimes(1);
});
