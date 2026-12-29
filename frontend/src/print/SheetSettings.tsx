// SPDX-License-Identifier: AGPL-3.0-only
import { CheckboxField, SelectField, TextField } from "../ui";

export type Unit = "mm" | "in";
export type Sheet = {
  paper: "A4" | "A3" | "Letter" | "Legal" | { width_mm: number; height_mm: number };
  orientation: "auto" | "portrait" | "landscape";
  insert_width_mm: number;
  insert_height_mm: number;
  margin_mm: number;
  gap_mm: number;
  offset_x_mm: number;
  offset_y_mm: number;
  allow_rotation: boolean;
  cut_marks: boolean;
};

export function SheetSettings({ sheet, unit, onChange }: {
  sheet: Sheet;
  unit: Unit;
  onChange: (sheet: Sheet, unit: Unit) => void;
}) {
  const update = (changes: Partial<Sheet>) => onChange({ ...sheet, ...changes }, unit);
  const custom = typeof sheet.paper === "object" ? sheet.paper : undefined;
  const scale = unit === "in" ? 25.4 : 1;

  function length(label: string, mm: number, change: (mm: number) => void) {
    // Keep exact saved millimetres when toggling units. Only round an edited field.
    return <TextField label={label + " (" + unit + ")"} type="number" step="any" required
      value={Number.isFinite(mm) ? Number((mm / scale).toFixed(unit === "in" ? 6 : 7)) : ""}
      onChange={(event) => change(Number((event.target.valueAsNumber * scale).toFixed(7)))} />;
  }

  return <>
    <SelectField label="Paper" value={custom ? "custom" : String(sheet.paper)}
      onChange={({ target }) => update({ paper: target.value === "custom"
        ? { width_mm: 210, height_mm: 297 } : target.value as Sheet["paper"] })}>
      <option>A4</option><option>A3</option><option value="Letter">US Letter</option>
      <option>Legal</option><option value="custom">Custom</option>
    </SelectField>
    <SelectField label="Units" value={unit}
      onChange={({ target }) => onChange(sheet, target.value as Unit)}>
      <option value="mm">Millimetres</option><option value="in">Inches</option>
    </SelectField>
    {custom && <div className="grid grid-cols-2 gap-3">
      {length("Paper width", custom.width_mm, (width_mm) => update({ paper: { ...custom, width_mm } }))}
      {length("Paper height", custom.height_mm, (height_mm) => update({ paper: { ...custom, height_mm } }))}
    </div>}
    <SelectField label="Orientation" value={sheet.orientation}
      onChange={({ target }) => update({ orientation: target.value as Sheet["orientation"] })}>
      <option value="auto">Best fit</option><option value="portrait">Portrait</option>
      <option value="landscape">Landscape</option>
    </SelectField>
    <div className="grid grid-cols-2 gap-3">
      {length("Insert width", sheet.insert_width_mm, (insert_width_mm) => update({ insert_width_mm }))}
      {length("Insert height", sheet.insert_height_mm, (insert_height_mm) => update({ insert_height_mm }))}
      {length("Margin", sheet.margin_mm, (margin_mm) => update({ margin_mm }))}
      {length("Gap", sheet.gap_mm, (gap_mm) => update({ gap_mm }))}
    </div>
    <small>Use the insert size. Leave room for the seal inside the pouch.</small>
    <CheckboxField label="Allow card rotation" checked={sheet.allow_rotation}
      onChange={({ target }) => update({ allow_rotation: target.checked })} />
    <CheckboxField label="Include cut marks" checked={sheet.cut_marks}
      onChange={({ target }) => update({ cut_marks: target.checked })} />
    <div className="grid grid-cols-2 gap-3">
      {length("Shift right", sheet.offset_x_mm, (offset_x_mm) => update({ offset_x_mm }))}
      {length("Shift down", sheet.offset_y_mm, (offset_y_mm) => update({ offset_y_mm }))}
    </div>
    <small>Negative values shift left or up. Check the 100 mm rulers at actual size before adjusting placement.</small>
  </>;
}
