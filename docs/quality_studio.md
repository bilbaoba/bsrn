# BSRN Quality Studio 1.3.0 — user and API guide

Quality Studio is an optional local interface for reviewing **one-minute** BSRN station-to-archive data, one UTC station-month per workspace. The scientific algorithms, thresholds and flag semantics are those of the upstream `bsrn` package: Studio introduces no QC test, no threshold and no new flag. It records operator decisions next to the automatic results, never in place of them.

Studio 1.3.0 is the version of the Studio interface; the `bsrn` package keeps its own version (0.2.1).

## Install and start

```sh
pip install -e '.[studio]'
bsrn-studio --demo --workspace ./demo-review        # synthetic month, no real observations
bsrn-studio --library ./bsrn-library                # persistent station library
bsrn-studio run1126.dat.gz --library ./bsrn-library # import, then open the library
```

The server listens on `127.0.0.1:8765` and opens the browser once it is ready (`--no-browser` to prevent it). If the port is in use, choose another with `--port`, or `--port 0` for any free port. Ctrl+C stops the server. Every asset, Plotly included, is served locally: no CDN, no network. An optional upstream clear-sky model (`--clear-sky ineichen`) may need network data; none is downloaded by default.

The default library is `~/.bsrn/studio/` (`--library` to change it). Importing identical content resumes the same review; changed content becomes a distinct version. A legacy review workspace can be reopened directly, or copied into the library:

```sh
bsrn-studio ./review-run1126
bsrn-studio --library ./bsrn-library --adopt ./review-run1126
```

Legacy workspaces without their original archive support review, CSV and reports, but cannot produce a complete station-to-archive file. Do not commit the library or user configuration to Git.

### Windows, macOS, Linux and WSL

The commands are the same on every platform; quote paths that contain spaces. Paths may contain accents and other Unicode characters.

- **Windows:** close other programs using a workspace before deleting it, since an open file blocks its folder. Keep the library path short (under about 120 characters) unless long paths are enabled.
- **WSL:** Studio opens the Windows browser (set `BROWSER` to use another one). Prefer a library in the Linux file system (`~/…`) to one under `/mnt/c`, and do not open the same library from Windows and WSL at the same time.
- **Network drives:** avoid them for an active library, because SQLite locking is unreliable there.

## Workflow

The navigation rail follows the five steps of the work, then two read-only tools. Each view has one purpose.

| View | Purpose | Edits data |
| --- | --- | --- |
| 1. **Station Library** | Import `.dat`/`.dat.gz` files or whole folders, find and open a station-month version, delete (recoverable). | No |
| 2. **Monthly Overview** | Month-level results only: review progress, availability, automatic QC by family, anomalies to review, flag distribution per day, days needing attention, availability per component. Every cell drills down to the day. | No |
| 3. **Daily QC** | Review automatic results by exception and declare manual flags on one UTC day. | Yes |
| 4. **Metadata** | Check and edit the logical records LR0001–LR0009 of the file. | Yes |
| 5. **Finalize & Export** | Final check, readiness, remaining work, revision-pinned reports and exports, creation of a new data version, batch reports. | Acknowledgement, new version |
| Analysis | Closure scatter, day comparison, solar geometry, instrument health. | No |
| Versions | Compare two source versions of a station-month and transfer compatible decisions. | Transfer only |

A context bar under the page title shows the station, month, source file (click the ⓘ for the QC mode, the `bsrn` version and the hashes to copy), journal revision, validated share and save state.

### Importing files

**Import files** accepts any number of files, chosen or dropped, and whole folders with their subfolders. Only the names `XXXMMYY.dat` and `XXXMMYY.dat.gz` are kept; the number of other files is shown. The browser may ask to confirm the "upload" of a folder: the files only go to Studio, on your own computer.

The chosen files are listed by station and year, all selected. Clear the box of a file, a year or a station to leave it out; the files left out stay listed, so they can be selected again. When two files have the same station and month, their folders are shown to tell them apart. Years start folded beyond 36 files.

Files are imported one after the other, by station and in chronological order. The progress bar shows the file being validated and checked by the automatic QC, which takes a few seconds per file. The estimated remaining time appears after two files; it follows the last eight files, so it adjusts when new files come after files already in the library.

- A rejected file does not stop the import. Rejected files are listed first at the end, with the reason.
- **Stop** (or closing the dialog, or Esc) ends the import after the current file. Imported files are kept, and the remaining ones stay listed to resume.
- A file that is already in the library is recognised by its content, and its review is preserved. The same folder can therefore be imported again to add only the new files.

### Browsing the library

**Station archives** groups the files by station, and by year when a station has files from at least two years. Only the most recent year starts open. Groups you open or close stay that way until the page is reloaded, and a search opens every group with a result.

**Delete station…**, at the bottom of an open station, removes all its files and reviews at once, including those hidden by the filters. Type the station name to confirm (case and accents are ignored). See [recovery](#workspace-recovery-and-backup).

### Monthly Overview

The view fits one desktop screen. The flag distribution matrix has one column per UTC day and, by default, one row per test family (PPL, ERL, Closure, Diffuse ratio, K-index, Tracker); **Show tests** expands it to individual tests. Missing data and Manual QC are condensed into one row each and expand on demand (missing per variable and missing statistics; rejected, suspect, overrides). Colour depth is the share of affected minutes; hatched cells were not evaluable. A click on a cell opens the day on the first anomaly of that family or test. **Continue with …** resumes on the first open anomaly of the next day to review, critical first.

### Daily QC — Automatic QC mode

Automatic results are accepted by default. The operator acts only by exception.

- The **anomaly queue** (side panel) lists the open anomalies of the day or month; **N/P** or the arrows of the inspector move between them. Opening an anomaly zooms on it and selects its variables.
- The charts follow the context: an anomaly shows the variables its tests need, the test limits and references and, for the combined tests, the test quantity (closure ratio, k, kb/kt, tracker indices) with its limits. Limits are recomputed only when the workspace was flagged by the installed upstream version (`qc_mode=upstream`, same `bsrn` version); they reproduce the upstream flags exactly (tested) and are explanatory, never new flags. Without them, a closure residual is shown.
- The flag strip shows one row per test of the anomaly and one **Final** row per target variable. Without a focused anomaly it shows one row per family, Missing and Operator.
- The **Selection Inspector** shows four columns:
  - the anomaly and its stepper;
  - the tests, each with its condition and failed minutes (click one to focus it);
  - the result per variable, distinguishing **Automatic** (flagged), **Operator** (overridden, confirmed) and **Final** (excluded, kept);
  - the decision.
- Intervals are shown with their last minute included, exactly the flagged minutes: an isolated flag at 12:35 is shown as 12:35 (1 min).
- **Override** keeps cells flagged by the tests, with a required reason. **Restore** returns to the automatic result. Both are limited to the anomaly, and to the drawn selection if there is one.
- **Mark reviewed & next** records that the anomaly was examined, without changing data. After the last one, the day stays open so that it can be validated. **Mark all … reviewed** requires a scientific note and is one reversible journal entry.
- **Validate day** stays disabled while non-missing anomalies are open. Source gaps are informational and do not block it.

### Daily QC — Manual QC mode

Switching mode with **M** keeps the day, the zoom and the selection.

- Select an **interval** (tool B, drag on the chart, or type start/end, both included: 12:35 → 12:35 is the single minute 12:35), or **exact points** (tool X: draw a box around the samples to flag; the variables of the picked samples are selected). With exact points, the flag applies to every picked minute for each chosen variable.
- Choose the variables, then the flag: **Reject**, **Suspect** or **Note**. A reason is required for Reject and Suspect; a Note requires text and does not change data. Accepting data flagged by an automatic test is done in Automatic mode (Override).
- The **Manual flags** list (side panel) is the ledger of the day. Selecting an entry loads it into the inspector:
  - **Save changes** replaces it with one journaled edit (same scope, or a new one);
  - **Delete flag** undoes it. An edited flag is undone version by version, so that the previous version does not come back. Every version remains in the journal.

The plotted layer (raw, after automatic QC, final, raw vs final) and the additional panels (longwave, temperature, humidity, pressure…) are chosen in the Series menu. The splitter between the charts and the inspector can be dragged (double-click resets); both side panel and inspector can be collapsed. Layout preferences are browser-local.

### Metadata

The view lists the nine metadata records of the file, with the state of each one: as in the source file, edited, to check, unsaved changes, or absent. The form of the selected record is in the middle; the consistency findings and the text that will be written in the archive, compared with the source, are on the right.

- **Check while typing.** Values are validated against the BSRN format (type, width, codes, ASCII only). A record with an invalid value cannot be saved. An invalid value that was already in the source file is reported, but does not prevent other changes.
- **Save record** adds one entry to the journal, with the author, the date and an optional reason. **Undo** cancels it; **Revert to the source file** restores the original record as a new entry. Unsaved changes are kept when changing view, but not when the page is reloaded.
- **Copy from another month** fills in the form from another file of the same station. Nothing is saved until you save the record, and change dates are not copied.
- **Changed during this month** asks for the day, hour and minute of the change (UTC), and marks the record `*C` in the archive.
- LR0001: the station, month and version are fixed; only the list of quantities can be edited. LR0005 (radiosonde) and LR0006 (ozone) can be added or removed. The other records are compulsory.
- Latitude and longitude follow the BSRN convention (0–180 from the South Pole, 0–360 from 180° W); the usual coordinates are shown under the fields.

**Consistency** compares the records with each other: instruments of LR0009 described in LR0008 and operating, quantities of LR0001 with an instrument, `@LR4000CONST` constants matching the pyrgeometers, coordinates close to the station directory. These findings need a human decision: they appear as one warning in the final check, to correct or to acknowledge with a justification.

The source file is never modified. Edited records are written at export; every other record keeps its original bytes. Editing requires the original archive, so it is not available in the demo or in legacy workspaces.

### Data versions

The data version is the fourth number of LR0001. GCOS-174 allows 1 to 99, and asks for a higher version when corrected data are submitted again. **Version 0 is a Studio convention, not a BSRN version**: it marks raw data, before any quality control, and is shown as `RAW · v0`. A v0 file can be imported, reviewed and exported as a draft. It cannot be exported as a final archive: create version 1 first.

**Create version…** (Finalize & Export) is available once the final check is passed. For a file that is already v1 or higher, Studio first asks whether that version was submitted to the archive:

- **submitted** — the correction needs a higher version (the next free number is proposed);
- **never submitted** — the version number is kept, and the cleaned archive is downloaded.

A new version is a new file in the library, linked to the one it comes from:

| Content | In the new version |
| --- | --- |
| Rejected values, automatic or manual | Written with the BSRN missing codes |
| Edited metadata | Written in the records |
| Overrides and suspect flags | Carried over as one reversible `TRANSFER` entry |
| Reviewed anomalies, validated days | Carried over, except for days where the automatic QC finds a new anomaly |
| Notes, acknowledgement of the final check | Stay in the previous review |

The automatic QC runs again on the new file, and the final check must be passed, or its warnings acknowledged, before its final export. The previous file and its review are unchanged.

### Keyboard

| Key | Action |
| --- | --- |
| N / P | Next / previous anomaly |
| Enter | Primary action of the inspector (mark reviewed & next, apply, validate) |
| O | Override (automatic mode) |
| R | Restore (automatic mode) / Reject (manual mode) |
| S | Suspect (manual mode) |
| M | Switch Automatic QC / Manual QC |
| Z / B / X | Zoom / interval / exact points (manual mode) |
| ← / → | Previous / next day |
| V | Validate day |
| Esc | Clear the selection |
| Ctrl+Z / Ctrl+Shift+Z | Undo / redo the last journal action |
| ? | Help |

Shortcuts are disabled while typing in a form field.

### Read-only tools

- **Analysis** — closure scatter for a day, comparison of up to seven days on the same UTC clock, solar geometry (saved geometry, or upstream `get_solar_position` when station coordinates are available; missing geometry is reported, not invented), instrument health across imported months (availability, automatic failures, retained daytime P99, nocturnal offset, daytime closure, constant runs). These are diagnostics, not QC tests.
- **Versions** — compare two immutable snapshots of the same station and UTC month, and transfer compatible manual decisions (identical minute context, metadata, schema and QC provenance, no decision in the target) as one reversible `TRANSFER` event after explicit confirmation.

## Access profiles and authentication

By default Studio is a **trusted local owner** with access to every imported station. To restrict one local invocation, or to start a read-only executive view:

```sh
bsrn-studio --library ./bsrn-library --station RUN --operator mathieu
bsrn-studio --library ./bsrn-library --role executive
```

These CLI profiles are not authenticated accounts and do not protect against local filesystem access. For separate identities, enable the optional HTTP Basic authentication with a JSON file. Generate a salted PBKDF2-SHA256 hash for **each** user. The command prompts for the password twice; use at least 12 characters:

```sh
python -m bsrn.studio.auth
```

Create `users.json` outside the repository, with the generated hashes in place of the placeholders (never plaintext passwords):

```json
{
  "run-operator": {"role": "operator", "station": "RUN", "password_hash": "REPLACE_WITH_GENERATED_HASH"},
  "committee-reviewer": {"role": "executive", "password_hash": "REPLACE_WITH_GENERATED_HASH"}
}
```

- `operator`: one required three-letter station code. May import, review, undo/redo, validate, acknowledge scientific warnings and export, for its own station only.
- `executive`: read-only access to all imported stations; add `"station": "RUN"` to restrict the account to one station. May inspect reports, check readiness and download permitted data. Cannot modify reviews or import files.
- The authenticated operator identity comes from the server, not from the browser. Station and write permissions are enforced on every workspace endpoint, reports and downloads included.

```sh
chmod 600 users.json   # macOS, Linux; on Windows restrict access in the file properties
bsrn-studio --library ./bsrn-library --users ./users.json --no-browser
```

Restart Studio after changing the configuration. The CLI binds to **loopback only**. Never expose HTTP Basic authentication over plaintext HTTP on a network. Studio is not a hardened public service. A deployment for geographically distributed stations needs:

- an audited HTTPS reverse proxy or institutional identity integration;
- access controls on the library;
- rate and upload limits;
- backup and recovery;
- security testing.

## Workspace recovery and backup

- **Delete** (Station Library) removes one exact source version and its review from the active catalogue, after confirming the station, month, filename, hash and revision. Operators can remove only their own station's files; executive reviewers cannot remove files.
- **Delete station…** does the same for every file of one station, under the same permissions, after its name is typed. Nothing is removed if a file was added or reviewed since the list was displayed. If a folder is in use (Windows), the removal stops there: the files already removed are in `.trash`, the others stay in the library.
- Removal moves the whole workspace to `<library>/.trash/<workspace-id>-<unique-id>`; data and journal are not erased. To restore it, stop Studio and move the folder back to `<library>/<workspace-id>` (the 64-character prefix), without overwriting an existing workspace.
- Back up the complete library while Studio is stopped: source files, snapshots, manifests, SQLite journals and, where appropriate, `.trash`.

## Review semantics

Three layers are always distinct:

1. **Automatic result** — upstream flags mapped to their target variables exactly like `mask_failed_irradiance(flag_remove=False)`. A flag whose required input is missing is not applied.
2. **Operator decision** — journal entries: `ACCEPT` (override), `REJECT`, `SUSPECT`, `RESET` (restore), `ANNOTATE`, `TRANSFER`, with operator, time, reason, comment and exact cells.
3. **Final flag** — the replay of the journal over the automatic result: the latest active decision wins per cell. Missing source values stay missing.

`METADATA` entries replace one logical record of the header and never change measurements, flags or day validation. The latest active entry of a record wins.

Event status (`REVIEW_EVENT`, `REVIEW_EVENTS`, `INVESTIGATE_EVENT`, `DEFER`, `REOPEN_EVENT`) and day validation (`VALIDATE_DAY`, `REOPEN_DAY`) never change measurement validity. A later decision on a validated day invalidates its validation.

## Python interface

```python
from bsrn import BSRNDataset
from bsrn.studio import Studio
from bsrn.review import ReviewSession

ds = BSRNDataset.from_file('run1126.dat.gz')
studio = Studio.from_dataset(ds, './review-run1126')
studio.run()

s = ReviewSession.open('./review-run1126')     # no web dependency
raw, final = s.raw_data(), s.effective_data()
log = s.history()
e = s.append('REJECT', operator='reviewer', expected_revision=len(log), review_origin='manual',
             reason='TRACKER_MALFUNCTION', comment='Confirmed with closure plot',
             selection={'start': '2026-11-10T09:45:00Z', 'end': '2026-11-10T09:50:00Z', 'variables': ['bni']})
s.append('SUSPECT', operator='reviewer', expected_revision=e['revision'], review_origin='manual',
         reason='TRACKER_MALFUNCTION', selection=e['selection'], replaces=e['revision'])   # edit
ledger = s.manual_flags(day='2026-11-10')
```

`ReviewSession.create(path, frame, 'RUN')` accepts a timezone-aware, unique, minute-aligned UTC month with upstream column names (`ghi`, `bni`, `dhi`, `lwd`, …) and flags from `run_qc`; missing sentinels must already be NaN. Pass `qc_mode='upstream'` when the flags were computed by the installed `bsrn` (this enables test diagnostics), `qc_mode='none'` for untested data. Selections are half-open intervals (`start`, `end`; the single minute 12:35 is `12:35`, `12:36`, which the interface displays as 12:35) or exact minutes (`points`), with variables.

The metadata records can also be read and rewritten without Studio:

```python
from bsrn.archive import header

raw = open('run1126.dat', 'rb').read()
fields = header.read_header(raw)['0008']['fields']
fields['instruments'][0]['operating'] = True
clean, errors, notices = header.validate_record('0008', fields)
if not errors:
    raw = header.rewrite(raw, {'0008': clean}, version=2)   # every other record keeps its bytes
```

The flag registry `bsrn.review.flags` is the single description of tests used by the engine, the API and the interface: family, label, target variables (identical to upstream masking, tested), required inputs and condition text.

## HTTP API

### 1.3.0

- `POST /api/library/delete-station` (`station`, `workspaces`: the revision of each workspace id) removes all the files of a station. It answers 409 when `workspaces` is not the exact current content of the station.

### 1.2.0

- `GET /api/metadata?revision=N` returns the metadata records (fields, archive text, problems) and the consistency findings; `GET /api/metadata/specs` describes the fields; `GET /api/metadata/from?source=ID&record=0008` reads a record of another month of the same station.
- `POST /api/metadata/preview` (`record`, `fields`) validates without saving. `POST /api/metadata` (`record`, `fields`, `comment`, `operator`, `expected_revision`) saves; `fields: null` removes LR0005 or LR0006.
- `POST /api/versions/create` (`version`, `operator`, `expected_revision`) creates a data version and returns its workspace `id` and what was carried over.
- `GET /api/final-check` adds the `header` check and `source_version`; `GET /api/library` adds `parent` to each file.
- `GET /api/archive` refuses the final export of a v0 file; drafts remain available.

### 1.0.0

- `GET /api/state` adds `registry` (families, tests, variables) and `diagnostics` (whether test limits can be recomputed); `flag_targets` is replaced by the registry.
- `GET /api/day/{day}` adds `diagnostics` (per test: condition, references and limits, test quantities) and `ledger` (active manual flags of the day with origin, revision, cells and exact runs). The previous `bounds` field is removed.
- `POST /api/action` accepts `replaces` (revision of an active `ACCEPT`/`REJECT`/`SUSPECT`/`ANNOTATE` decision to edit, for operator decisions only). Unchanged edits are rejected with `NO_CHANGE`. In automatic mode (`review_origin=automatic`) only `ACCEPT`, `REJECT` and `RESET` are accepted.

The other endpoints are unchanged: library, import, monthly overview, final check and acknowledgement, reports, exports, history, versions and transfer, analysis tools, batch reports. Every POST requires the session token; permissions are enforced by the server.

## Persistence and replay

- `manifest.json`: schema, station, UTC range, upstream version, QC mode and parameters, dataset UUID, snapshot SHA-256.
- `snapshot.npz`: immutable numeric snapshot (raw values, derived context, original automatic flags), loaded with `allow_pickle=False` and checksummed.
- `review.sqlite`: append-only events with revision, time, operator, reason, comment, exact selection and changed cell ranges. Triggers forbid update and delete; writes use `BEGIN IMMEDIATE` and an expected revision.

Replay follows revision order. `UNDO`/`REDO` append events; an edit (`replaces`) deactivates the edited decision while it is active itself. Recent projections are cached by journal state and are never exposed for mutation. Back up a workspace (snapshot and journal together) while Studio is stopped. New journal actions (`REVIEW_EVENTS`, `replaces`) cannot be replayed by older Studio releases, and metadata edits (`METADATA`) are ignored by them without warning: do not downgrade a workspace that contains them.

## Scope and limitations

Minute data only; one station-month per workspace; a local, single-process service (optimistic revision checks, not distributed concurrency). Combined tests indicate an inconsistency between components, not which instrument is faulty. The final archive requires the original source file and passing structural and round-trip checks; drafts require explicit confirmation. Studio is not an officially endorsed BSRN workflow; validation on real station archives remains the operator's responsibility.

## Tests

```sh
pip install -e '.[studio]' pytest httpx
pytest -q                              # engine, API, library, quality, evidence parity
pip install playwright && playwright install chromium
pytest -q tests/test_studio_browser.py # browser workflows (skipped without Chromium)
```

See [architecture](studio_architecture.md), [audit](studio_audit.md), [changelog](studio_changelog.md) and [test report](studio_test_report.md).
