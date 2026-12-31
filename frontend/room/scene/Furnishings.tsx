// SPDX-License-Identifier: AGPL-3.0-only

export function Plant() {
  return (
    <svg aria-hidden="true" className="room-plant" viewBox="0 0 106 146">
      <g stroke="var(--ui-ready)" fill="none" strokeWidth="3" strokeLinecap="round">
        <path d="M52 109 Q53 50 26 29M52 112 Q54 78 86 53M54 111Q54 77 10 65M53 113Q43 56 62 15" />
      </g>
      <g fill="var(--ui-ready)">
        <path d="M42 52Q47 9 7 8Q6 39 42 52" />
        <path d="M65 77Q65 38 102 33Q101 72 65 77" />
        <path d="M38 84Q35 52 1 54Q6 83 38 84" />
      </g>
      <g fill="var(--ui-ready)" opacity=".7">
        <path d="M50 43Q40 9 73 0Q81 28 50 43" />
        <path d="M52 65Q45 37 80 27Q81 51 52 65" />
        <path d="M55 105Q64 72 102 82Q91 103 55 105" />
      </g>
      <path fill="var(--ui-primary)" d="M23 102H84L78 134Q76 145 66 145H40Q29 145 28 134Z" />
      <path fill="none" stroke="var(--room-glow)" strokeWidth="4" d="M28 119L39 127L53 119L65 127L79 119" />
      <rect x="20" y="96" width="66" height="11" rx="5" fill="var(--ui-primary)" />
      <path d="M24 107H83" stroke="var(--ui-on-primary)" strokeWidth="3" opacity=".25" />
    </svg>
  );
}

export function Lamp() {
  return (
    <svg aria-hidden="true" className="room-lamp" viewBox="0 0 120 180">
      <ellipse cx="60" cy="174" rx="36" ry="5" fill="var(--ui-on-primary)" />
      <path d="M60 30V164M39 172H81" stroke="var(--ui-on-primary)" strokeWidth="7" strokeLinecap="round" />
      <path d="M92 66V105" stroke="var(--ui-on-primary)" strokeWidth="2" />
      <circle cx="92" cy="106" r="4" fill="var(--ui-primary)" />
      <path d="M40 173Q33 161 36 149Q43 124 60 121Q77 124 84 149Q87 161 80 173Z" fill="var(--ui-primary)" />
      <path d="M42 155Q42 141 56 134" stroke="var(--room-glow)" strokeWidth="5" strokeLinecap="round" fill="none" />
      <path d="M24 6Q60 -2 96 6L115 72Q60 86 5 72Z" fill="var(--room-shade)" />
      <path d="M43 6L33 74M77 6L87 74M60 5V77" stroke="var(--room-glow)" strokeWidth="5" opacity=".6" />
      <ellipse cx="60" cy="72" rx="55" ry="7" fill="var(--room-glow)" />
    </svg>
  );
}
