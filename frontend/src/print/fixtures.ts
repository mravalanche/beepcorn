// SPDX-License-Identifier: AGPL-3.0-only
export const sheet = {
  paper: "A4", orientation: "auto", insert_width_mm: 58, insert_height_mm: 87,
  margin_mm: 5, gap_mm: 2, allow_rotation: true, cut_marks: true, offset_x_mm: 0, offset_y_mm: 0,
};

export const cards = ["The Last Rowboat", "Greenhouse Orbit", "Midnight Express"].map((title, index) => ({
  id: index + 1, target: { title, kind: index === 1 ? "series" : "film" },
  current_design: {
    revision: 3, printed: false, has_artwork: false,
    design: { template: ["branded", "framed", "borderless"][index], font: "fredoka", crop: "fill" },
  },
}));

export const initial = {
  unit: "mm", sheet,
  cards: cards.map(({ id }) => ({ card_id: id, revision: 2 })),
  items: cards.map(({ target, current_design }) => ({ ...target, ...current_design })),
};

export const layout = {
  width_mm: 210, height_mm: 297, count: 9, rotated: false,
  placements: Array.from({ length: 9 }, (_, i) => ({
    x_mm: 5 + i % 3 * 60, y_mm: 5 + Math.floor(i / 3) * 89, width_mm: 58, height_mm: 87,
  })),
  cut_marks: [[{ x1: 2, y1: 5, x2: 4, y2: 5 }]],
};
