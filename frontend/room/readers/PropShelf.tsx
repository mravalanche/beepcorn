// SPDX-License-Identifier: AGPL-3.0-only
import { type DragEvent } from "react";
import { Button, MediaCard, SelectField } from "../../src/ui";
import { Poster } from "../scene/Poster";
import { type Card, type Reader, bindingLabel } from "./model";

export function PropArt({ card }: { card: Card }) {
  return card.tile === undefined ? (
    <span className="room-sticker" data-state={card.sticker} data-binding={card.binding} aria-hidden="true">
      <svg viewBox="0 0 52 52" stroke="currentColor" strokeWidth="3" strokeLinecap="round" fill="none">
        <rect x="3" y="3" width="46" height="46" rx="11" />
        {card.sticker === "disabled" ? (
          <path d="M15 26H37" />
        ) : card.sticker === "unreadable" ? (
          <path d="M16 16L36 36M16 36L36 16" />
        ) : card.binding === "unknown" ? (
          <path d="M18 21C18 10 36 10 34 21C33 27 26 25 26 31M26 38V39" />
        ) : (
          <>
            <circle cx="15" cy="26" r="2" fill="currentColor" />
            <path d="M22 19Q28 26 22 33M28 14Q38 26 28 38M34 10Q48 26 34 42" />
          </>
        )}
      </svg>
    </span>
  ) : <Poster tile={card.tile} />;
}

function pickerLabel(card: Card) {
  if (card.alias === "blank") return "Sticker 1";
  if (card.alias === "spare") return "Sticker 2";
  return card.alias[0].toUpperCase() + card.alias.slice(1);
}

export function PropShelf({ cards, readers, selected, onSelect, onDragStart, onDragEnd, disabled }: {
  cards: readonly Card[];
  readers: readonly Reader[];
  selected: Card;
  onSelect: (alias: string) => void;
  onDragStart: (event: DragEvent, card: Card) => void;
  onDragEnd: () => void;
  disabled?: boolean;
}) {
  return (
    <>
      <div className="room-card-picker">
        <SelectField label="Physical card" value={selected.alias} onChange={event => onSelect(event.target.value)}>
          {cards.map(card => (
            <option key={card.alias} value={card.alias}>{pickerLabel(card)}</option>
          ))}
        </SelectField>
      </div>
      <ul className="room-props" aria-label="Physical cards" role="list">
        {cards.map(card => {
          const held = readers.find(reader => reader.card === card.alias);
          const active = card.alias === selected.alias;
          return (
            <li
              key={card.alias} data-selected={active} draggable={!held && !disabled}
              onDragStart={event => onDragStart(event, card)} onDragEnd={onDragEnd}
            >
              <MediaCard title={card.label} artwork={<PropArt card={card} />}
                status={{
                  label: held ? `On ${held.name}` : bindingLabel(card),
                  tone: held ? "pending" : card.binding === "verified" ? "ready" : "neutral",
                }}
                details={(
                  <Button
                    variant={active ? "primary" : "secondary"}
                    aria-label={`Select ${card.label}`} aria-pressed={active}
                    onClick={() => onSelect(card.alias)}
                  >
                    {active ? "Selected" : "Select"}
                  </Button>
                )}
              />
            </li>
          );
        })}
      </ul>
    </>
  );
}
