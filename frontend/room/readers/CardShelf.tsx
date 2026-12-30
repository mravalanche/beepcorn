// SPDX-License-Identifier: AGPL-3.0-only
import { useRef, useState } from "react";
import { Button, Feedback, SelectField, StatusLabel } from "../../src/ui";
import { PropArt, PropShelf } from "./PropShelf";
import { ReaderDetails, ReaderGuidance } from "./ReaderDetails";
import { type Card, type Reader, type ReaderActions, bindingLabel, canReport, canUsePhone } from "./model";
import "./shelf.css";

const dragType = "application/x-beepcorn-room-card";

function slotLabel(reader: Reader, card?: Card) {
  if (reader.card) return card?.label ?? "Occupied";
  if (!reader.connected) return "Offline";
  if (reader.pairing === "present") return "Pairing";
  return "Empty";
}

function destination(reader: Reader) {
  if (reader.conflict) return "Conflicting configuration";
  if (reader.role === "unassigned") return "Unassigned";
  if (reader.role === "programming") return "Programming only";
  if (!reader.profile || !reader.destination) return "Incomplete configuration";
  return `${reader.profile} · ${reader.destination}`;
}

function ReaderControls({ reader, selected, held, elsewhere, disabled, onCommand }: ReaderActions & {
  reader: Reader;
  selected?: Card;
  held?: Card;
  elsewhere?: Reader;
}) {
  const occupied = !!reader.card;
  const unavailable = disabled || !canReport(reader);
  const phone = reader.pairing === "phone" && canUsePhone(reader);
  const current = occupied ? held : selected;
  const keepHeld = reader.pairing === "verify" || reader.pairing === "confirm";
  const label = occupied
    ? keepHeld ? "Keep the card in place" : "Waiting for a lift"
    : elsewhere ? `Lift from ${elsewhere.name} first` : "Empty";
  return (
    <div className="room-reader-control">
      <div className="room-reader-selection">
        {current && <div className="room-mini"><PropArt card={current} /></div>}
        <div>
          <strong>{current?.label ?? (occupied ? "Unknown card" : "No card selected")}</strong>
          {current && <span className="room-sticker-state"> · {bindingLabel(current)}</span>}
          <p aria-live="polite">{reader.name} · {destination(reader)} · {label}</p>
        </div>
        <div className="ui-page-actions">
          {occupied ? (
            <>
              <Button variant={keepHeld ? "secondary" : "primary"} disabled={disabled} onClick={() => onCommand(reader.alias, { op: "lift" })}>
                Lift
              </Button>
              <Button variant="secondary" disabled={unavailable} onClick={() => onCommand(reader.alias, { op: "report" })}>
                Report again
              </Button>
              <Button variant="secondary" disabled={unavailable} onClick={() => onCommand(reader.alias, { op: "rescan" })}>
                Lift and rescan
              </Button>
            </>
          ) : (
            <>
              {phone && (
                <Button
                  disabled={unavailable || !selected || selected.alias !== reader.phoneCard || !!elsewhere}
                  onClick={() => selected && onCommand(reader.alias, { op: "phone", card: selected.alias })}
                >
                  Copy phone write
                </Button>
              )}
              <Button
                variant={phone ? "secondary" : "primary"} disabled={disabled || !selected || !!elsewhere}
                onClick={() => selected && onCommand(reader.alias, { op: "present", card: selected.alias })}
              >
                Present
              </Button>
            </>
          )}
        </div>
      </div>
      <ReaderGuidance reader={reader} />
      <ReaderDetails reader={reader} card={current} />
    </div>
  );
}

export function CardShelf({ cards, readers, disabled, onCommand, onSelection }: ReaderActions & {
  cards: readonly Card[];
  readers: readonly Reader[];
  onSelection?: (reader: Reader, card?: Card) => void;
}) {
  const [cardAlias, setCard] = useState<string | undefined>(readers[0]?.card ?? undefined);
  const [readerAlias, setReader] = useState<string>();
  const [dragging, setDragging] = useState<string>();
  const drag = useRef<string | null>(null);
  const selected = cards.find(card => card.alias === cardAlias) ?? cards[0];
  const reader = readers.find(item => item.alias === readerAlias) ?? readers[0];
  const location = (alias: string) => readers.find(item => item.card === alias);
  const held = (item: Reader) => cards.find(card => card.alias === item.card);

  function chooseCard(alias: string) {
    const target = location(alias) ?? reader;
    setCard(alias);
    if (target) {
      setReader(target.alias);
      onSelection?.(target, cards.find(card => card.alias === alias));
    }
  }

  function chooseReader(target: Reader) {
    setReader(target.alias);
    if (target.card) setCard(target.card);
    onSelection?.(target, held(target) ?? selected);
  }

  function endDrag() {
    drag.current = null;
    setDragging(undefined);
  }

  return (
    <section className="room-shelf" aria-label="Cards and readers">
      <div className="room-shelf-header">
        <h2>Card shelf</h2>
        <span>Choose a card and a reader, then present.</span>
      </div>
      <div className="room-selection">
        {selected ? (
          <PropShelf
            cards={cards} readers={readers} selected={selected} disabled={disabled}
            onSelect={chooseCard} onDragEnd={endDrag}
            onDragStart={(event, card) => {
              if (disabled || location(card.alias)) {
                event.preventDefault();
                return;
              }
              event.dataTransfer.setData(dragType, card.alias);
              event.dataTransfer.effectAllowed = "move";
              drag.current = card.alias;
              setDragging(card.alias);
            }}
          />
        ) : <Feedback>No physical cards available.</Feedback>}
        {reader && (
          <div className="room-reader-picker">
            <SelectField
              label="Reader" value={reader.alias}
              onChange={event => {
                const target = readers.find(item => item.alias === event.target.value);
                if (target) chooseReader(target);
              }}
            >
              {readers.map(item => (
                <option key={item.alias} value={item.alias}>{item.name} · {item.card ? "Held" : slotLabel(item)}</option>
              ))}
            </SelectField>
          </div>
        )}
      </div>
      {reader ? (
        <>
          <div className="room-slots" role="group" aria-label="Physical readers">
            {readers.map(item => {
              const active = item.alias === reader.alias;
              const occupant = held(item);
              const available = !disabled && !item.card && dragging && !location(dragging);
              return (
                <Button
                  key={item.alias} aria-pressed={active} variant="secondary"
                  aria-label={`Select ${item.name} reader`}
                  data-drop={!!available} onClick={() => chooseReader(item)}
                  onDragOver={event => {
                    if (available) {
                      event.preventDefault();
                      event.dataTransfer.dropEffect = "move";
                    }
                  }}
                  onDrop={event => {
                    event.preventDefault();
                    const alias = event.dataTransfer.getData(dragType);
                    const card = cards.find(prop => prop.alias === alias);
                    if (available && alias === drag.current && card) {
                      setCard(alias);
                      setReader(item.alias);
                      onSelection?.(item, card);
                      onCommand(item.alias, { op: "present", card: alias });
                    }
                    endDrag();
                  }}
                >
                  <span className="room-pad" data-held={!!item.card} aria-hidden="true">
                    {occupant ? <PropArt card={occupant} /> : (
                      <svg viewBox="0 0 36 36" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">
                        <circle cx="18" cy="25" r="2" />
                        <path d="M12 19Q18 13 24 19M7 14Q18 4 29 14" />
                      </svg>
                    )}
                  </span>
                  <span>
                    {item.name}
                    <StatusLabel tone={!item.connected ? "error" : item.card ? "pending" : "neutral"}>
                      {available ? "Drop here" : slotLabel(item, held(item))}
                    </StatusLabel>
                  </span>
                </Button>
              );
            })}
          </div>
          <ReaderControls
            reader={reader} selected={selected} held={held(reader)}
            elsewhere={selected && location(selected.alias)}
            onCommand={onCommand} disabled={disabled}
          />
        </>
      ) : <Feedback>No readers available.</Feedback>}
    </section>
  );
}
