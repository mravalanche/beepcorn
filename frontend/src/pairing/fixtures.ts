// SPDX-License-Identifier: AGPL-3.0-only
import type { Card } from "./BatchPicker";
import type { Session } from "./SessionStep";

export const readers = [
  { id: "desk", name: "Desk reader", methods: ["writer", "phone"] },
  { id: "hall", name: "Hall reader", methods: ["phone"] },
];

export const cards: Card[] = ["Winter Express", "Bridge of Lanterns"].map((title, index) => ({
  id: index + 1,
  target: { title, kind: index ? "series" : "film" },
  paired: index === 1,
  current_design: {
    revision: 2, printed: index === 0, has_artwork: false,
    design: { template: "branded", font: "fredoka", crop: "fill" },
  },
}));

export const url = "https://www.home-assistant.io/tag/7a02a74a-92b8-4895-ba6c-a262c8826515";
export const initial: Session = {
  id: "sample", reader_id: "desk", version: 1, method: "writer", card_ids: [1, 2],
  completed: 0, status: "present", tag_url: null, replace_title: null,
};
