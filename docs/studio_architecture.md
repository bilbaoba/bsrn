# Studio 1.3.0 — architecture

Studio separates three concerns that were previously interleaved: the scientific engine (Python, no web dependency), the HTTP service (a thin FastAPI layer), and the interface (native ES modules, no build step). Scientific results are computed once, server-side; the browser only displays them and sends journaled commands.

## Backend

| Module | Responsibility |
| --- | --- |
| `bsrn.review.flags` | Single flag registry: variables (labels, units), test families, and per test the label, target variables (identical to upstream `mask_failed_irradiance`, tested), required inputs and condition text. Priority (PPL and Tracker are critical) and family grouping. |
| `bsrn.review.session` | `ReviewSession`: immutable snapshot, append-only SQLite journal, deterministic replay, queue of anomalies, day summaries, monthly quality, manual-flag ledger (`manual_flags`). Edits (`replaces`) and undo/redo are resolved in `_active`. A small LRU (4 entries) caches projections by journal state; it returns copies. |
| `bsrn.review.missing` | Applicability of flags when inputs are missing (inputs come from the registry). |
| `bsrn.studio.evidence` | Read-only test diagnostics for a day: limits, references and test quantities recomputed with upstream formulas, only when the workspace was flagged by the installed upstream version. A parity test checks they reproduce the upstream flags exactly. |
| `bsrn.archive.header` | Reads, validates, cross-checks and rewrites LR0001–LR0009 with the `LR*` models and `LR_SPECS`. No dependency on Studio. |
| `bsrn.studio.metadata` | Current header = source records + active `METADATA` entries; preview, save, findings for the final check. |
| `bsrn.studio.versions` | Carries a review over to the version created from it. |
| `bsrn.studio.quality`, `reports`, `archives`, `analysis`, `library`, `auth` | Unchanged responsibilities: monthly overview and final check, reports, archive rewriting, analysis tools, station library, profiles. |
| `bsrn.studio.app` | FastAPI routes, local-only guard, session token, permissions, static assets (explicit media type per suffix). |
| `bsrn.studio.server` | Port reservation, browser launch once the server accepts connections, shutdown. |
| `bsrn.studio.files` | UTF-8 JSON, staging folders and folder renames that behave the same on every platform. |

No scientific algorithm, threshold or flag semantics changed. Registry metadata (labels, conditions) is descriptive; targets and inputs reproduce the existing mapping.

### Runtime dependencies

The `studio` extra adds five packages to `bsrn`. All are required, and none has a platform-specific variant to choose.

| Package | Used for |
| --- | --- |
| `fastapi` | Routes and validation |
| `uvicorn` (without the `standard` extra) | HTTP server |
| `python-multipart` | Archive uploads |
| `plotly` | Only its bundled `plotly.min.js`, served locally |
| `reportlab` | PDF reports, imported on demand |

Plotly is the heaviest: about 70 MB installed for one 4.9 MB script. Replacing it would mean shipping that script in the `bsrn` wheel.

## Frontend

```text
assets/
  index.html            shell: top bar, rail, page head, view container, toast
  css/studio.css        one stylesheet built on design tokens
  img/                  banner and rail artwork (webp)
  js/main.js            routing (#/view/day), rail, context bar, help, keyboard dispatch
  js/core/
    store.js            central state: set(patch) → subscribers(changedKeys); browser prefs
    actions.js          the only writer: open workspace, load day, commit, undo/redo, openEvent
    api.js              fetch wrapper, workspace scoping, token, downloads
    qc.js               registry accessors, colours, cell layers (automatic/decision/final), time helpers
    dom.js              element factory, icons, modal, toast
  js/components/
    timechart.js        stacked panels on one UTC axis: zoom, interval/box selection, click
    calendar.js         month calendar with day status
  js/views/
    library.js importdialog.js monthly.js daily.js dailychart.js inspector.js metadata.js finalize.js analysis.js versions.js
```

State keys:

- **Context:** `catalogue`, `workspaceId`, `session`, `view`, `day`, `dayData`.
- **Review focus:** `mode`, `range`, `selection`, `variables`, `eventId`, `testFocus`, `ledgerRev`.
- **Display and status:** `draft`, `layer`, `extras`, `busy`, `saving`.

Views subscribe and re-render only the parts whose keys changed. Day loads are generation-numbered, so a stale response is ignored. Every write goes through `actions.commit()` with the expected revision; a 409 reloads the state; `NO_CHANGE` is reported without a new revision.

### Daily view

- `dailychart.context()` derives what the operator looks at: focused anomaly, focused tests, the variables they need, the target variables.
- `buildSpec()` turns it into panels:
  - measurements, with flag markers per cell kind;
  - limits and references of the focused tests;
  - test quantities;
  - the flag strip.
- `inspector.js` renders the Selection Inspector for the active mode. The chart and the inspector read the same store, so zoom, cursor, selection and focus stay synchronised.

## Data flow

0. **Import:** one `POST /api/import` per file, sent by `importdialog.js`. The progress needs no server state, and the other requests are served between two files.
1. **Library:** `GET /api/library` → open → `GET /api/state` (registry, queue, days, history, monthly quality).
2. **Monthly:** `GET /api/monthly-overview?revision=N`, cached per revision.
3. **Daily:** `GET /api/day/{day}` → raw, automatic, effective and manual layers, flags, diagnostics, ledger.
4. **Action:** `POST /api/action` → new revision → refresh the state and the day.
5. **Metadata:** `GET /api/metadata?revision=N` → form → `POST /api/metadata/preview` while typing → `POST /api/metadata` → new revision.
6. **Finalize:** `GET /api/final-check`, `/api/report`, `/api/archive`, `/api/export.csv`, `/api/history.json`.
7. **New version:** `POST /api/versions/create` → final check → `header.rewrite(version=n)` → ordinary import, with the automatic QC → `carry_over` fills in the new journal before the workspace is listed.

## Invariants

- Source files, snapshots and automatic flags are immutable; decisions live only in the journal.
- The header of an export is the source header with the edited records replaced; all other bytes before the data are identical to the source.
- A version is never overwritten: a new version is a new workspace with a link to its parent.
- Automatic result, operator decision and final flag are computed and displayed separately.
- Day validation and anomaly status never change measurement validity.
- No file of a workspace stays open between two operations: use `contextlib.closing` with `sqlite3.connect`, whose own context manager does not close. Text files always state their encoding.
- Only the reviewed revision is exported; drafts require confirmation; archives require the original source.
