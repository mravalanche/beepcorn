// SPDX-License-Identifier: AGPL-3.0-only
import { Children, useId, useState, type ReactNode } from "react";
import { useMedia } from "./use-media";
import { Button, StatusLabel, type StatusTone } from "./primitives";

export function SearchFilters({ label, search, filters, activeFilters = 0 }: {
  activeFilters?: number;
  label: string;
  search: ReactNode;
  filters?: ReactNode;
}) {
  const compact = useMedia("(width < 43rem)");
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  return (
    <div className="ui-search-filters" role="search" aria-label={label}>
      <div className="ui-search-field">{search}</div>
      {filters && compact && (
        <Button variant="secondary" aria-expanded={expanded} aria-controls={id}
          onClick={() => setExpanded(!expanded)}>
          Filters{activeFilters > 0 && ` (${activeFilters})`}
        </Button>
      )}
      {filters && <div id={id} hidden={compact && !expanded} className="ui-filter-fields">{filters}</div>}
    </div>
  );
}

export function MediaGrid({ children }: { children: ReactNode }) {
  return <ul className="ui-media-grid" role="list">{Children.map(children, (card) => card && <li>{card}</li>)}</ul>;
}

export function MediaCard({ title, artwork, poster, href, status, details }: {
  title: string;
  artwork?: ReactNode;
  poster?: { src: string; alt?: string };
  href?: string;
  status?: { label: string; tone?: StatusTone };
  details?: ReactNode;
}) {
  const [brokenPoster, setBrokenPoster] = useState<string>();
  return (
    <article className="ui-media-card">
      <div className="ui-poster">
        {artwork ?? (poster && poster.src !== brokenPoster ? (
          <img src={poster.src} alt={poster.alt ?? ""} loading="lazy" onError={() => setBrokenPoster(poster.src)} />
        ) : <span>No poster</span>)}
      </div>
      <div className="ui-media-details">
        <h2>{href ? <a href={href}>{title}</a> : title}</h2>
        {status && <StatusLabel tone={status.tone}>{status.label}</StatusLabel>}
        {details}
      </div>
    </article>
  );
}

export function ActivityRow({ title, timestamp, timeLabel, status, children }: {
  title: string;
  timestamp: string;
  timeLabel: string;
  status?: { label: string; tone?: StatusTone };
  children?: ReactNode;
}) {
  return (
    <li className="ui-activity-row">
      <div>
        <h2>{title}</h2>
        {children}
      </div>
      <div className="ui-activity-meta">
        <time dateTime={timestamp}>{timeLabel}</time>
        {status && <StatusLabel tone={status.tone}>{status.label}</StatusLabel>}
      </div>
    </li>
  );
}
