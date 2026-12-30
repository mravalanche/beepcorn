// SPDX-License-Identifier: AGPL-3.0-only
import "./poster.css";

// Zero-based tiles from the local, fictional atlas documented in design/DESIGN.md.
export function Poster({ tile, fallback = "No artwork" }: { tile?: number; fallback?: string }) {
  return tile !== undefined && Number.isInteger(tile) && tile >= 0 && tile < 6
    ? <span className="room-poster" data-tile={tile} aria-hidden="true" />
    : <span className="room-poster-fallback">{fallback}</span>;
}
