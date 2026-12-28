// SPDX-License-Identifier: AGPL-3.0-only
import { useState } from "react";
import brandMark from "./brand-mark.svg";

type CardDesignPreviewProps = {
  title: string;
  kind: "film" | "series";
  design: {
    template: "borderless" | "framed" | "branded";
    crop: "fill" | "fit";
    font: "fredoka" | "dm-sans";
  };
  artwork?: string;
};

export function CardDesignPreview({ title, kind, design, artwork }: CardDesignPreviewProps) {
  const [brokenArtwork, setBrokenArtwork] = useState<string>();
  return (
    <figure className="ui-card-design-preview" data-template={design.template}
      data-crop={design.crop} data-font={design.font} aria-label="Card preview">
      <div className="ui-card-design-artwork">
        {artwork && artwork !== brokenArtwork
          ? <img src={artwork} alt="" onError={() => setBrokenArtwork(artwork)} />
          : <span>No artwork selected</span>}
      </div>
      <figcaption>
        {design.template === "branded" && <img src={brandMark} alt="" />}
        <div>
          <strong>{title}</strong>
          {design.template === "branded" && <small>{kind === "film" ? "Film" : "Series"}</small>}
        </div>
      </figcaption>
    </figure>
  );
}
