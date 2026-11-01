# Job Card Lab (`/labs/sample`)

**Status:** lab shipped; the user picked Header band (2026-11-01). The lab now carries that pick
as the "Your pick" preset, waiting on their sign-off before `index.html` changes.

## Why

The user finds the New Jobs / Saved card poorly designed and asked for a sandbox to pick a
replacement before anything changes in the app. The problems with today's card
(`index.html`, the two `<article>` copies driven by `decorate()`):

- **Truncation everywhere.** The title clamps at 2 lines, the description at 4, and the company
  and location ellipsize to one line. Nothing can be expanded in place.
- **Clipped tooltips.** The card sets `content-visibility:auto`, which implies paint containment,
  so the CSS `[data-tip]` bubbles are cut off at the card edge (the outer icons' tips most of all).
  The hover lift (`transform`) also makes each card its own stacking context, so a tip that pokes
  out can be painted under a neighbouring card.
- **Rigid rows.** Location and pay share one non-wrapping row, so a long pay string or
  location squeezes the other.

## What was built

A standalone page, `utils/frontend/templates/labs/sample.html`, served by `app.py` at
`/labs/sample`. Plain HTML and vanilla JS, not dc-runtime, so it can't disturb the app.

- **Data:** `GET /api/jobs?with_analysis=1` and `GET /api/profile` (for favorite companies) from
  the active workspace, plus four built-in stress cards (very long title, company, location and
  pay strings, an unbreakable token, and a job with no pay, industry or match).
- **Read-only:** every card button is inert and only shows a toast. Save and star toggle a local
  visual state. The one exception is "Open posting", which opens the job link.
  `tests/frontend/test_labs_sample.py` asserts the page issues only those two GETs.
- **Six layouts:** Current (a faithful copy, for comparison), Clean stack, Header band, Score
  rail, List rows, and Minimal + drawer, plus a "compare every style" mode.
- **Knobs:** minimum card width, stage width (to test narrow lanes and phones), density, equal
  row heights, title and description line limits, in-place "Show more", meta as chips, inline
  text or table, match as badge, ring or bar, date format, primary buttons (two, compact, hidden),
  secondary actions (labeled, icons, on-hover, ⋯ menu), tooltip engine (floating vs. today's CSS),
  per-field visibility, theme, edge, radius, hover effect, and paint containment on/off to
  reproduce today's clipping.
- **Fixes demonstrated:** a floating tooltip layer (one body-level element, clamped to the
  viewport); the ⋯ menu uses the Popover API (top layer, so no card can clip it); all meta rows
  wrap and use `overflow-wrap:anywhere` instead of ellipsis.
- **Export:** "Export my pick" shows the settings as JSON plus a free-text notes field, ready to
  paste back. Settings persist per browser in `localStorage`.

## The pick (2026-11-01)

The user exported **Header band** with a flat edge, glow hover, match badge, 2-line description,
and all fields shown, plus three requests:

1. **Location and pay were too long** ("Research Triangle Park, Durham–Chapel Hill, North
   Carolina, United States"; "USD145,000 - USD210,000 yearly + equity + sign-on bonus"). The user
   likes the chips but wants them clean.
2. **Drop the Generate button** (it is unreliable right now).
3. **A 3×2 grid of labeled buttons:** Details, Save, Hide, Block company, Open posting, Applied.

What the lab added in response, all selectable knobs:

- **`fmtLocation`** (`Location`: City, ST ∣ City ∣ As listed). The US country is dropped, state
  names become two-letter codes, and middle parts (a metro area, a county) are dropped. Non-US
  locations keep their country, and anything starting "Remote" reads "Remote". Across the 411
  distinct locations in the database the longest result is 27 characters.
- **`fmtPay`** (`Pay`: compact ∣ As listed). One currency symbol, thousands as `k`, and one
  period suffix: `$174k–252k/yr`, `$21–29/hr`, `£38k–53k/yr`. The first listed figure wins when a
  string gives several (zones, levels, cities, monthly-then-hourly). A missing period is inferred
  from the size (≥ 1000 → `/yr`). Bonus, equity, OTE or commission text becomes a trailing `+`.
  All 646 distinct pay strings parse, and the longest result is 16 characters.
- In both cases the listed string stays reachable: it is the chip's hover tip, and the expanded
  details (List rows, Minimal) show it unformatted.
- **`3×2 grid`** action mode. Generate is gone and Applied is the grid's one filled button
  (bottom-right). In cards narrower than 400px, "Block company" and "Open posting" shorten to
  "Block" and "Posting", keeping the full label as the tooltip and accessible name. An "icon over
  label" tile style is the alternative.
- The **"Your pick"** preset is the export above, with chips (the user's stated preference over
  the exported table), compact location and pay, and the grid.

`tests/frontend/test_labs_sample.py` runs both formatters under `node` (skipped without it)
against real board strings.

## Next

Once the user signs off on "Your pick": rebuild both card copies in `index.html` (and
`skeletonJobCard`) to match it, move `fmtLocation`/`fmtPay` into the Component (and the detail
panel's meta), remove `content-visibility:auto` from `cardStyle` (or move tips
to a floating layer), update `docs/design-system.md`, and decide whether the lab stays.
