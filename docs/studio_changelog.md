# Changelog

## Studio 1.3.0

Import of many files, and a library that stays readable with several years of data. Existing libraries and workspaces open unchanged; the HTTP API has one new endpoint.

### Import

- The import dialog accepts whole folders, subfolders included, chosen or dropped. The limit of 24 files is removed from the interface (`POST /api/import` keeps it per request).
- The chosen files are listed by station and year. A file, a year or a whole station can be unselected before the import; two files for the same month are marked.
- Files are imported one at a time, in chronological order, with a progress bar, the name of the current file and the estimated remaining time.
- The import can be stopped, then resumed with the remaining files.
- The result is summarised by number of files; rejected files are listed first, with the reason.

### Station Library

- A station with files from at least two years is grouped by year. Only the most recent year starts open; groups opened or closed by hand stay so until the page is reloaded.
- **Delete station…**, at the bottom of an open station, removes all its files and reviews after the station name is typed. A recovery copy of each file is kept in `.trash`.

### Context bar

- The ⓘ next to the source file opens a panel on click, with hashes to copy. It only had a browser tooltip, which did not always appear.

## Studio 1.2.0

Metadata editing and data versions. Existing libraries and workspaces open unchanged; an older Studio ignores metadata edits without warning and exports the original header, so do not go back to an older release once a file has some. No scientific algorithm, threshold or flag changed, and no new dependency.

### Metadata

- New **Metadata** view (step 4 of 5): edit LR0001–LR0009 with forms built from `LR_SPECS`, validation while typing, comparison with the source text, copy from another month, undo.
- The final check has a new item, "Metadata records (LR0001–LR0009)". Inconsistencies are warnings to correct or acknowledge, so a file that passed without warning in 1.1.0 may now ask for an acknowledgement.

### Data versions

- **Create version…** writes the cleaned data and edited metadata as a new version in the library, and carries over the review.
- Version 0 marks raw data (Studio convention, shown as `RAW · v0`). Its final export is refused: create version 1 first.

### `bsrn.archive`

- New `bsrn.archive.header` (read, validate, cross-check, rewrite) and `LR0009` model.
- Validators accept values they wrongly refused: latitudes and longitudes such as 69.1, e-mail addresses with several domain levels or a long extension, telephone numbers with parentheses, dots, slashes or hyphens.
- `LR0008.get_bsrn_format(LR0009Format=True)` aligns quantity codes of two or three digits.

## Studio 1.1.0

Compatibility with Windows, macOS, Linux and WSL (see the [test report](studio_test_report.md) for what was run). No new runtime dependency; existing libraries and workspaces open unchanged.

### Platforms

- Journals are closed as soon as they have been read or written. Connections left open could make import, adoption and deletion fail on Windows, where an open file blocks its folder.
- Renaming a workspace waits up to about 1.5 s for a transient Windows lock (antivirus, indexer).
- Imported workspaces get the ordinary permissions of the library folder, and adopted files are never read-only.
- JSON files are read and written as UTF-8 whatever the system language; a `users.json` saved with a byte order mark is accepted. Archive bytes are untouched.
- CSV exports use LF line endings everywhere (they were CRLF on Windows).
- The content type of every asset is declared by Studio and no longer depends on the system tables.

### Start and stop

- The browser opens when the server accepts connections, instead of after one second. Under WSL, the Windows browser is used unless `BROWSER` is set.
- A port already in use is reported with a clear message and exit code 1. `--port 0` selects any free port.
- Ctrl+C stops cleanly; requests still running after 10 s are cancelled.
- `~` is expanded in command-line paths on every shell.

### Intervals

- Intervals match the QC flags: the interface and reports show the last minute included (an isolated flag at 12:35 is 12:35, no longer 12:35–12:36), and the chart bands are centred on the flagged samples.
- Dragging on the chart selects only the samples inside the box; it used to add the minute before it. The typed end of a manual interval is now included.
- The journal and the API are unchanged (half-open `start`, `end`).

## Studio 1.0.0

Major refactoring of the interface around the review workflow: import → monthly analysis → daily QC → finalisation and export. Scientific algorithms, thresholds and flag semantics are unchanged. The `bsrn` package version is unchanged (0.2.1).

### Interface

- New shell and visual identity: navigation rail, compact page header, context bar (station, month, source, revision, validation, save state), one stylesheet built on design tokens.
- One view per purpose: Station Library, Monthly Overview, Daily QC, Finalize & Export, plus Analysis and Versions.
- **Monthly Overview** shows month-level results only and fits one screen:
  - review progress, availability, automatic QC by family and anomalies to review;
  - a day × family matrix with tests on demand and condensed Missing data and Manual QC groups;
  - days needing attention and availability per component;
  - drill-down to the exact anomaly.
- **Daily QC** has two modes that keep the day, the zoom and the selection:
  - **Automatic QC** works by exception: the anomaly queue, Override / Restore with a reason, and Mark reviewed & next. The day stays open after its last anomaly so it can be validated, and batch review requires a note.
  - **Manual QC** offers interval or exact-points selection, variable chips, Reject / Suspect / Note and a ledger of manual flags. Editing a flag is one journaled replacement; deleting it undoes every version.
- **Selection Inspector** — four contextual columns. The anomaly; the tests with their conditions; the per-variable result in three layers (Automatic, Operator, Final); and the decision.
- **Context-driven charts:**
  - variables, references, limits and test quantities follow the focused anomaly and test;
  - the flag strip has rows per test, family, missing and operator;
  - a 24-hour navigator; synchronised zoom, cursor and selection;
  - a resizable inspector.
- **Finalize & Export** — readiness first, remaining work, QC comparison, and every report and export of the revision.

### Engine and API

- `bsrn.review.flags`: single registry of variables, families and tests (targets identical to upstream masking).
- Test diagnostics for all families (PPL, ERL, Closure, Diffuse ratio, K-index, Tracker), recomputed with upstream formulas when the workspace was flagged by the installed version; exact parity with upstream flags is tested.
- `POST /api/action` accepts `replaces` to edit an active operator decision atomically; automatic mode accepts override, confirmation and restore only.
- `GET /api/day` returns `diagnostics` and the day's manual-flag `ledger` (replacing `bounds`); `GET /api/state` returns the `registry` (replacing `flag_targets`).
- Projection cache keyed by journal state; returned arrays are copies.

### Removed

- The 1 Hz reference inspector (minute data only), named layout profiles, lasso selection, the Analysis distribution tab and the Settings & Reference view. See [audit](studio_audit.md).

### Compatibility

- Existing workspaces open unchanged; no migration. Journals containing `REVIEW_EVENTS` or edits (`replaces`) cannot be replayed by older Studio releases.

## 0.8 and earlier

- 0.8 separated monthly preview, daily review and publication.
- 0.7 introduced the visual identity and recoverable deletion.
- 0.6 added version comparison, instrument health, layouts, neighbouring days, batch reports and solar geometry.
- 0.5 added the monthly dashboard, filtered queue, layers, final checks and reports.
- 0.4 clarified missing values and monthly flags.
- 0.3 added the persistent library, imports/exports and permissions.
- 0.2 added no-op prevention and exact changed ranges.
