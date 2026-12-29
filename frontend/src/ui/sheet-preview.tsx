// SPDX-License-Identifier: AGPL-3.0-only
import brandMark from "./brand-mark.svg";

export type SheetItem = {
  title: string;
  kind: "film" | "series";
  design: {
    template: "borderless" | "framed" | "branded";
    crop: "fit" | "fill";
    font: "fredoka" | "dm-sans";
  };
  artwork?: string;
};

type Size = { width_mm: number; height_mm: number };
export type SheetLayout = Size & {
  count: number;
  rotated: boolean;
  placements: (Size & { x_mm: number; y_mm: number })[];
  cut_marks: { x1: number; y1: number; x2: number; y2: number }[][];
};

function Insert({ item, width, height }: { item: SheetItem; width: number; height: number }) {
  const { design, title, artwork, kind } = item;
  const branded = design.template === "branded";
  const inset = Math.min(2.4, width / 10, height / 10);
  const frame = design.template === "framed" ? inset : 0;
  const footer = Math.min(branded ? 16 : 13, height / 3);
  const mark = Math.min(8.8, width / 6, footer - inset);
  const font = Math.min(12 * 25.4 / 72, width / 13, (footer - inset) / (branded ? 3 : 2.25));
  const left = branded ? 2 * inset + mark : inset;
  const area = {
    x: frame, y: frame, width: width - 2 * frame,
    height: height - frame - (design.template === "borderless" && design.crop === "fill" ? 0 : footer),
  };
  return <svg width={width} height={height} overflow="hidden">
    <title>{title}</title>
    <rect {...area} fill="var(--ui-canvas)" />
    {artwork && <image {...area} href={artwork}
      preserveAspectRatio={design.crop === "fit" ? "xMidYMid meet" : "xMidYMid slice"} />}
    <rect y={height - footer} width={width} height={footer} fill="var(--ui-surface)" />
    {branded && <>
      <image x={inset} y={height - (footer + mark) / 2} width={mark} height={mark} href={brandMark} />
      <text x={left} y={height - inset / 2} fill="var(--ui-muted)" fontSize={Math.min(8 * 25.4 / 72, font * 0.75)}>
        {kind === "film" ? "Film" : "Series"}
      </text>
    </>}
    <text x={left} y={height - footer + inset + font * 0.7} fill="currentColor" fontSize={font}
      className={design.font === "fredoka" ? "font-display" : "font-sans"} fontWeight="700">{title}</text>
    <rect width={width} height={height} fill="none" stroke="var(--ui-border)" strokeWidth={0.4} />
  </svg>;
}

export function SheetPreview({ layout, items, label }: {
  layout: SheetLayout;
  items: SheetItem[];
  label: string;
}) {
  return <svg viewBox={`0 0 ${layout.width_mm} ${layout.height_mm}`} role="img" aria-label={label}
    className="w-full max-h-screen">
    <rect width={layout.width_mm} height={layout.height_mm} fill="none" stroke="var(--ui-border)" strokeWidth={0.6} />
    {items.map((item, index) => {
      const { x_mm: x, y_mm: y, width_mm: width, height_mm: height } = layout.placements[index];
      return <g key={index}>
        <g transform={layout.rotated ? `translate(${x} ${y + height}) rotate(-90)` : `translate(${x} ${y})`}>
          <Insert item={item} width={layout.rotated ? height : width} height={layout.rotated ? width : height} />
        </g>
        {layout.cut_marks[index]?.map((mark, line) =>
          <line key={line} {...mark} stroke="currentColor" strokeWidth={0.18} />)}
      </g>;
    })}
  </svg>;
}
