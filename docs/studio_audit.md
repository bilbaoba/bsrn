# Studio 1.0.0 — audit of the refactor

This inventory compares the interface before the refactor (a single 81 kB script, `studio.js`, with `monthly.js`, `reference.js` and one stylesheet) with 1.0.0. Every feature is kept, moved or removed for a stated reason.

## Kept and moved

| Before | 1.0.0 |
| --- | --- |
| Library: import, search, filters, hash, versions, recoverable deletion | Station Library: same functions, grouped by station, sortable, import dialog with per-file result |
| Monthly dashboard, detailed monthly heatmap (also in Analysis) | Monthly Overview: one matrix (families, tests on demand, condensed Missing and Manual QC groups), drill-down to the anomaly |
| Event queue: filters, priorities, defer, investigate, reopen, batch review | Daily QC side panel and inspector; batch review requires a note and is one reversible entry |
| Retain/exclude on automatic events | Automatic QC: Override / Restore, limited to failed cells of the anomaly or selection |
| Manual accept/reject/suspect/reset/annotate, ledger, undo/redo | Manual QC: Reject / Suspect / Note, ledger with edit (one journaled replacement) and delete. Accept of automatically flagged data is Override in Automatic mode; Reset is Restore |
| Point / box / lasso selection | Interval (tool B) and exact points in a box (tool X), the latter sent as the existing `points` selection |
| Raw / automatic / effective comparison on several pages | One layer selector in Daily QC (Series menu) |
| PPL / ERL / closure reference bounds | Diagnostics for every test family (limits, references, test quantities), version-gated, parity-tested |
| Day comparison, solar geometry, instrument health, closure scatter | Analysis |
| Version comparison and transfer | Versions |
| Final check, acknowledgement, reports, exports, batch reports | Finalize & Export |
| Dataset information (Settings & Reference) | Context bar: source file, QC mode, upstream version and hashes; test conditions in the inspector |

## Removed

| Feature | Reason |
| --- | --- |
| 1 Hz reference inspector (`reference.js`) | Out of scope: Studio reviews minute data only. It was inspection-only and wrote nothing. |
| Named layout profiles (custom colours, panel order, fixed Y ranges) | Replaced by context-driven panels. The Series menu keeps optional panels and the plotted layer, remembered per browser. |
| Lasso selection | Exact samples are picked with the box tool (time × value); a free-form lasso is rarely needed on one-minute series and was dropped to keep one selection gesture per purpose. The journal still accepts any `points` selection. |
| Distribution / statistics tab of Analysis | Duplicated the monthly matrix and the availability table. |
| Settings & Reference view | Its content moved to the context bar, the inspector and the help dialog. |

Removed features did not write to the journal; no workspace needs migration.

## Code

- The old frontend files (`studio.js`, `monthly.js`, `reference.js`, `studio.css`) are deleted. Flag metadata that existed in several places (targets, inputs, families, priorities, labels) now comes from `bsrn.review.flags`.
- Bounds were recomputed in the browser; diagnostics are now computed server-side by `evidence.py`.
- Repeated full journal replays are cached by journal state.

## Scientific invariants checked

- Registry targets equal upstream masking targets for every test (parametrised test).
- Recomputed limits and quantities reproduce upstream flags exactly where the test is evaluated (synthetic day exercising every test, including tracker).
- Edits, undo, restore and ledger ownership are covered by engine tests; the projection cache is tested against a full replay.
- No threshold, test, flag name or mapping was changed.
