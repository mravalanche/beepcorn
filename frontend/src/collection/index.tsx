// SPDX-License-Identifier: AGPL-3.0-only
import { useId, useState } from "react";
import { Button, CollectionPage, MediaCard, MediaGrid, SearchFilters, SelectField, TextField } from "../ui";
import "./collection.css";

const cards = [
  { title: "Midnight Express", genre: "Thriller", year: 2024, paired: true, printed: true },
  { title: "The Last Rowboat", genre: "Adventure", year: 2023, paired: true, printed: false },
  { title: "Greenhouse Orbit", genre: "Science fiction", year: 2025, paired: false, printed: true },
  { title: "The Lemon Terrace", genre: "Comedy", year: 2022, paired: true, printed: true },
  { title: "Desert Observatory", genre: "Science fiction", year: 2021, paired: false, printed: false },
  { title: "Lantern Crossing: The Long Way Through the Valley", genre: "Adventure", year: 2025, paired: true, printed: false },
].map((card, index) => ({ ...card, index }));

const genres = [...new Set(cards.map((card) => card.genre))].sort();

export function ReferenceCollection({ initialSearch = "" }: { initialSearch?: string }) {
  const searchId = useId();
  const [search, setSearch] = useState(initialSearch);
  const [genre, setGenre] = useState("");
  const [pairing, setPairing] = useState("");
  const [printing, setPrinting] = useState("");
  const query = search.trim().toLowerCase();
  const matchingCards = cards.filter((card) =>
    (!query || card.title.toLowerCase().includes(query)) &&
    (!genre || genre === card.genre) &&
    (!pairing || card.paired === (pairing === "paired")) &&
    (!printing || card.printed === (printing === "printed")),
  );

  function clearFilters() {
    setSearch("");
    setGenre("");
    setPairing("");
    setPrinting("");
    document.getElementById(searchId)?.focus();
  }

  return (
    <CollectionPage
      title="Reference collection"
      filters={
        <SearchFilters
          activeFilters={[pairing, printing, genre].filter(Boolean).length}
          label="Card filters"
          search={
            <TextField
              id={searchId}
              type="search"
              label="Search cards"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          }
          filters={
            <>
              <SelectField label="Pairing" value={pairing} onChange={(event) => setPairing(event.target.value)}>
                <option value="">All states</option>
                <option value="paired">Ready</option>
                <option value="unpaired">Needs pairing</option>
              </SelectField>
              <SelectField label="Print status" value={printing} onChange={(event) => setPrinting(event.target.value)}>
                <option value="">All states</option>
                <option value="printed">Printed</option>
                <option value="unprinted">Not printed</option>
              </SelectField>
              <SelectField label="Genre" value={genre} onChange={(event) => setGenre(event.target.value)}>
                <option value="">All genres</option>
                {genres.map((item) => <option key={item} value={item}>{item}</option>)}
              </SelectField>
              {(search || genre || pairing || printing) && (
                <Button variant="secondary" onClick={clearFilters}>Clear filters</Button>
              )}
            </>
          }
        />
      }
    >
      <p className="reference-count" role="status">
        {matchingCards.length === 0 ? "No cards match these filters." : `${matchingCards.length} ${matchingCards.length === 1 ? "card" : "cards"}`}
      </p>
      {matchingCards.length > 0 && (
        <MediaGrid>
          {matchingCards.map((card) => (
            <MediaCard
              key={card.title}
              title={card.title}
              artwork={
                <span
                  className="reference-poster"
                  aria-hidden="true"
                  style={{ backgroundPosition: `${(card.index % 3) * 50}% ${Math.floor(card.index / 3) * 100}%` }}
                />
              }
              status={card.paired ? { label: "Ready", tone: "ready" } : { label: "Needs pairing", tone: "pending" }}
              details={
                <>
                  <span className="reference-card-meta">{card.genre} · {card.year}</span>
                  <span className="reference-card-meta">{card.printed ? "Printed" : "Not printed"}</span>
                </>
              }
            />
          ))}
        </MediaGrid>
      )}
    </CollectionPage>
  );
}
