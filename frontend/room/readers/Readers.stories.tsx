// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { type Theme, ThemeProvider } from "../../src/theme";
import { RoomShell } from "../RoomShell";
import { CardShelf } from "./CardShelf";
import { cards, den, desk, hall, held, mismatch, phone, writing } from "./examples";
import type { Reader } from "./model";

const meta = { title: "Virtual Living Room/Readers", parameters: { layout: "fullscreen" } } satisfies Meta;
export default meta;

function Readers({ first }: { first: Reader }) {
  const [last, setLast] = useState("");
  return (
    <RoomShell connection="online">
      <CardShelf
        readers={[first, hall, phone, den]} cards={cards}
        onCommand={(target, command) => setLast(`Manual · ${target} · ${command.op}`)}
      />
      {last && <p role="status">{last}</p>}
    </RoomShell>
  );
}

function example(theme: Theme, reader: Reader): StoryObj<typeof meta> {
  return {
    render: () => (
      <ThemeProvider initialPreference={theme}>
        <Readers first={reader} />
      </ThemeProvider>
    ),
  };
}

export const LightIdle = example("light", desk);
export const DarkIdle = example("dark", desk);
export const LightHeld = example("light", held);
export const DarkHeld = example("dark", held);
export const LightWriting = example("light", writing);
export const DarkWriting = example("dark", writing);
export const LightMismatch = example("light", mismatch);
export const DarkMismatch = example("dark", mismatch);
