# Approved direction

Use light.png and dark.png as visual references. Both show the same collection. The upper brand board is reference material only. Do not render palette strips, giant logos or a tagline above the app navigation. Rebuild the interface with real components. The raster mock-ups are not final vector assets.

## Identity

Beepcorn in prose, lowercase rounded heavy wordmark, smiling striped coral popcorn carton with yellow popcorn and two contactless arcs. Cream keyline and cream wordmark in dark mode. Tagline “Tap. Watch. Enjoy.” for welcome and marketing. Keep the mascot for branding, empty states and onboarding. Preserve full colour artwork in both themes.

## Shared UI contract

Use tokens.json as proposed implementation values. Map once to semantic CSS variables and Tailwind utilities. Dark and light share markup and dimensions. System default with user override. Start with locally bundled DM Sans for controls and a heavy rounded display face such as Fredoka for headlines, subject to visual review and font licence checks. Keep the logo as separate SVG artwork. No remote fonts.

- Primitives own colour, type, spacing, radius, elevation, focus, icon size and motion. Buttons, fields, select, dialog, toast, badge and skeleton live here.
- Composites include AppNav, PageHeader, SearchFilters, MediaCard, ReaderPicker, StatusLabel, SheetPreview and ActivityRow. MediaCard uses one 2:3 poster slot, title and labelled state. Ready uses mint or dark green. Needs pairing uses amber. Reserve red for failures. Pairing and printing remain distinct in details and filters.
- Templates include CollectionPage for Cards and Library, StepFlow for setup and pairing, SettingsPage, PrintWorkspace and ActivityList. Routes bind data and actions only. Extract a shared variant before adding page-specific styling.
- Wide view matches the boards with navigation above title/action, filters and poster grid. Proposed mobile layout uses two columns, full-width search, filter drawer and compact labelled navigation. Collapse to one column if needed. Touch targets at least 44 px. Handle long titles, missing posters, keyboard navigation, reduced motion, loading, errors, offline and empty states.
- Storybook stories for each variant in both themes. Check 390 and 1440 px with deterministic mock posters. Test keyboard flow, visible focus, contrast, no colour-only states and clipping. Reject raw palette literals and arbitrary style values outside the token and primitive layer in CI. Scope exceptions to measured print geometry and artwork data. Review screenshot diffs before accepting baselines.

## Reference collection artwork

The six fictional poster illustrations use one atlas at `frontend/public/assets/fixture-posters.webp`. It was generated with the built-in image tool and encoded as WebP for the browser. The atlas is used by the Storybook fixture.

> Use case: stylized-concept. Create one square contact sheet for six original fictional Beepcorn movie-poster fixture illustrations, for CSS background atlas slicing. EXACTLY 3 equal-width columns by 2 equal-height rows with no padding, borders, gaps or white dividers; the straight boundaries are at one-third and two-thirds of width and one-half of height. Six independent 2:3 vertical illustrations. Row 1 left: midnight express train in snowy mountain pines, indigo and warm windows; center: small red rowboat at a foggy coral sunrise at sea; right: astronaut greenhouse with green foliage and Saturn beyond, yellow and teal. Row 2 left: sunny Mediterranean terracotta rooftop cat, lemon and blue; center: copper telescope and violet night sky on a desert plateau; right: misty evergreen gorge with warm lanterns on a suspension footbridge. Art-directed illustrated cinematic key art, high contrast with fine grain, visually distinct palettes, original. No writing, titles, letters, franchises, logos, watermarks, text, or shared scene crossing cells.
