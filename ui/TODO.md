# UI: to do

## Engine side (later, not from ui/)
- Engine labels must move to English. Until then ui/app/app.js translates them at display time:
  - section titles in `data/sections.json`: "Publishing — pépites", "M&A — studios établis", "Social — jeunes apps sociales"
  - tag / `traction_scope.tag`: "portée de traction : inconnue (Google Play, avis mondiaux)", "hit local (XX)", "en train de s'exporter"
  - `auto_review.verdict`: "à reformuler"
- Once they are English in the engine, delete the matching entries in `TAG_LABELS` / `VERDICT` in app.js.

## UI
- Methodology page (route `#/methodology` is a placeholder).
- PWA: manifest, service worker, home-screen icon; self-host Figtree (currently Google Fonts) so it works offline.
- Archive of past digests (one `ui/picks/<week>.md` per week).
- Check load time on 4G and install from Safari on iPhone (spec phase 3 checkpoint).
