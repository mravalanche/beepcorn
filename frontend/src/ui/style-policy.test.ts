// SPDX-License-Identifier: AGPL-3.0-only
import { expect, test } from "vitest";
import design from "../../../design/tokens.json";

const styles = import.meta.glob<string>(["/src/**/*.css", "/room/**/*.css"], {
  eager: true,
  import: "default",
  query: "?raw",
});
const routeMarkup = import.meta.glob<string>(
  ["/src/**/*.tsx", "/room/**/*.tsx", "!/src/ui/**", "!/**/*.test.tsx", "!/**/*.stories.tsx"],
  { eager: true, import: "default", query: "?raw" },
);

test("styles consume semantic colour tokens", () => {
  const literalColour = /[\s(:,]#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|(?:ok)?lab|(?:ok)?lch)\(/i;
  for (const [path, contents] of Object.entries(styles)) {
    expect(contents, path).not.toMatch(literalColour);
  }
});

test("route markup avoids arbitrary Tailwind style values", () => {
  const arbitraryUtility = /className\s*=\s*(?:"[^"]*\b[\w-]+-\[[^\]]+\]|'[^']*\b[\w-]+-\[[^\]]+\])/;
  for (const [path, contents] of Object.entries(routeMarkup)) {
    expect(contents, path).not.toMatch(arbitraryUtility);
  }
});

function contrast(first: string, second: string) {
  function luminance(hex: string) {
    const linear = [1, 3, 5].map((start) => {
      const channel = Number.parseInt(hex.slice(start, start + 2), 16) / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    });
    return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
  }
  const a = luminance(first);
  const b = luminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

test.each(["light", "dark"] as const)("text and focus tokens meet contrast in %s theme", (theme) => {
  function color(token: keyof typeof design.light) {
    const value = design[theme][token];
    return design.palette[value as keyof typeof design.palette] ?? value;
  }
  for (const background of ["canvas", "surface"] as const) {
    expect(contrast(color("text"), color(background))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(color("muted"), color(background))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(color("focus"), color(background))).toBeGreaterThanOrEqual(3);
  }
  expect(contrast(color("error"), color("surface"))).toBeGreaterThanOrEqual(4.5);
  expect(contrast(design.palette[design.shared.onPrimary as keyof typeof design.palette],
    design.palette[design.shared.primary as keyof typeof design.palette])).toBeGreaterThanOrEqual(4.5);
});
