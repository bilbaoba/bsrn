# Quality Studio (experimental)

Quality Studio is an optional local operator interface for a library of UTC station-month workspaces at **one-minute resolution**. Each review session still targets exactly one station-month. The scientific algorithms remain upstream `bsrn`; Studio does not introduce new QC tests or change thresholds.

## Install and start

```sh
pip install -e '.[studio]'
bsrn-studio --demo --workspace ./demo-review
bsrn-studio --library ./bsrn-library
bsrn-studio run1126.dat.gz --library ./bsrn-library
```

The demo contains synthetic measurements and injected flags, not actual BSRN observations. The CLI starts a local server bound to `127.0.0.1:8765`; `--port` and `--no-browser` are supported. It does not need a CDN. Optional upstream clear-sky models (`--clear-sky ineichen`, for example) may need network data; by default no clear-sky model is downloaded. The default local owner identity is self-declared. Optional `--users` config enables authenticated station/operator and read-only executive profiles. Do not expose this service directly over a network; use an audited HTTPS deployment.

## Workflow

1. Select a UTC day in the calendar. Orange days have outstanding flagged events. Review all days visually, including days without flags. The flag queue groups consecutive failed minutes, split at midnight; it is not an instrument-failure diagnosis.
2. Select an event to zoom and prefill target variables. The daily overview also supports a box selection for zoom. Choose raw, effective, or before/after; toggle available reference curves and extrema. Automatic flag rows and manual action rows are independent.
3. Click a measurement, box/lasso exact plotted timestamps, select flagged minutes, choose the entire day, or enter a half-open interval `[start,end)`. Selecting a curve **does not** implicitly choose the target variable; explicitly check target variables. All selected timestamps apply to all checked variables. The inspector reports the number of cells, failing flags and effective states. Missing cells cannot be reinstated.
4. Select a reason and enter a note as appropriate. Reject, accept, suspect, reset, or annotate. Accept explicitly overrides automatic rejection; suspect never reinstates already-invalid values. Reset restores the automatic decision for the selected cells. Mark the event reviewed separately, or defer it. This separation is intentional: changing one variable does not certify every flagged variable in an event.
5. Validate a day only after inspection and resolution of every flagged event. A subsequent relevant decision or reversal invalidates the day validation. Marking an event reviewed does not imply the values have been accepted. Deferred events prevent day validation.
6. Download the cleaned BSRN archive (`.dat` or `.dat.gz`), CSV, original archive or JSON journal; explicitly confirm a draft when review is incomplete. The CSV keeps original automatic flags and adds effective status/manual decision columns. The JSON journal includes dataset identity, QC version and configuration. Store the workspace together with any exported artifact.

Keyboard shortcuts: `A` accept, `R` reject, `S` suspect, `N/P` next/previous event, `V` validate day, `B/L` box/lasso, left/right day navigation, Escape clear selection, Ctrl/Cmd-Z undo, Ctrl/Cmd-Shift-Z redo. Shortcuts are inactive when editing a form input.

## Python interface

```python
from bsrn import BSRNDataset
from bsrn.studio import Studio
from bsrn.review import ReviewSession

# Fresh source: the adapter copies the dataset and rebuilds its unmasked cache.
ds = BSRNDataset.from_file('run1126.dat.gz')
studio = Studio.from_dataset(ds, './review-run1126')
studio.run()

# Later, or in a notebook; no web dependencies needed for review engine.
s = ReviewSession.open('./review-run1126')
raw = s.raw_data()
final = s.effective_data()
old = s.effective_data(revision=0)
log = s.history()

# Reject exactly five minutes of DNI; BSRN upstream uses column name bni.
e = s.append('REJECT', operator='reviewer', expected_revision=len(log),
    reason='TRACKER_MALFUNCTION', comment='Confirmed with closure plot',
    selection={'start':'2026-11-10T09:45:00Z',
               'end':'2026-11-10T09:50:00Z', 'variables':['bni']})
s.append('UNDO', operator='reviewer', expected_revision=e['revision'], target=e['revision'])
```

To start with a custom DataFrame, use `ReviewSession.create(path, frame, 'RUN')`. The input needs a timezone-aware unique minute-aligned `DatetimeIndex`, one UTC month, numeric columns with upstream names (`ghi`, `bni`, `dhi`, `lwd`, etc.) and QC flags from `run_qc`. Normalize missing-value sentinels to NaN yourself first. Add available `ghi_avg`, `ghi_min`, `ghi_max`, `ghi_std` (and equivalent columns for the other components) if you have them. No statistics are invented. The frame is reindexed to the whole UTC calendar month, so absent timestamps are represented as missing. For intentionally untested data pass `qc_mode='none'` explicitly. `NOT_TESTED` means no flag was available for that variable/instant; binary upstream pass flags do not distinguish pass vs not applicable.

The automatic baseline mirrors the component mapping of upstream `mask_failed_irradiance(flag_remove=False)`, without modifying raw data. All failed flags initially mark their mapped component invalid. Combined tests indicate inconsistency, not proof of which instrument is faulty; use the plots and operator decisions to resolve this. A manual reject masks the mean and any associated minute min/max/std values together. The original source and flags are preserved. No one-second aggregation is implemented.

For upstream LR0100 integration:

```python
record = s.to_lr0100()  # constructs upstream LR0100 model
# Use the upstream record formatter and station-to-archive workflow.
# This is not a full station-to-archive file with all metadata records.
```

The LR0100 adapter is based on the 0.2.1 public model API, but must be tested with actual upstream archive files before publication. CSV export is implemented and tested; full BSRN archive rewriting is available in library mode with an attached original archive (see README and upstream validation limitations). Parquet can be written by callers with `final.to_parquet(...)` when pyarrow is installed.

## Persistence and deterministic replay

- `manifest.json`: schema, station, UTC range, upstream version, QC parameters, dataset UUID and snapshot SHA-256.
- `snapshot.npz`: immutable numeric snapshot including raw values, derived context and original automatic flags; NumPy loads it with `allow_pickle=False`. No pickled objects. File checksum checked on reopening.
- `review.sqlite`: append-only events with revisions, time, operator, reason, comment and exact selection. SQLite triggers prevent normal update/delete operations. Transactions use `BEGIN IMMEDIATE` and optimistic expected-revision checking to avoid silent conflicting edits.

Decisions are replayed in original revision order. Latest active decision wins per cell. UNDO and REDO append new events targeting original decisions, and do not delete history. A restored older decision does not override a newer active decision. An annotation is non-destructive. The project is local, not cryptographically signed or tamper-proof against filesystem administrators. Copy the workspace after closing the application for a consistent backup. Treat the snapshot and journal as one unit. New automatic QC runs require a new workspace: the implementation does not automatically rebase decisions onto changed inputs.

## Scope and known limitations

This is an experimental PR candidate, not an officially endorsed BSRN workflow. One station-month per workspace, one minute, single local operator. The original BSRNDataset core is not patched. The web UI uses FastAPI and locally served Plotly.js; it sends at most one day of original minute samples, so no resampling algorithm is needed. The monthly flags heatmap counts unique failed/missing/reviewed minutes per day and category. Source gaps are grouped separately as informational events. There is deterministic priority triage, a station library, authenticated profiles, and an archive rewriter; no custom merge tolerance, external station comparison, user layout presets or distributed collaboration. These are reasonable follow-ups after validating the core workflow.

## Tests

```sh
pip install -e '.[studio]'
pip install pytest httpx
pytest -q tests/test_studio_review.py tests/test_studio_api.py
```

An upstream mapping parity test runs only when `bsrn.qc.wrapper` is importable. Additional release gates: run the existing upstream suite, validate on real station archives, verify cross-platform wheel contents and complete browser end-to-end testing (point/box/lasso selection, zoom, keyboard shortcuts, save/restore, error handling). The local engine/API tests are not scientific validation of any QC algorithms.

### v0.2: no-op prevention and partial overlap

The first explicit manual decision confirms or overrides automatic QC. Repeating the same decision is rejected at the engine level without a new revision. For mixed selections only changed, nonmissing measurement cells are recorded in `changes`, a mapping of variable to half-open integer ranges in the immutable monthly snapshot. `selection` records the original intent, `affected_cells` records the actual changed cell count. Replay honors the exact ranges, so undoing an older action cannot be defeated by an overlapping redundant request. Legacy schema-1 events without `changes` replay with their original semantics. Keep the updated engine with any workspace containing new events. Event resolution and measurement-level decisions are distinct; a previously reviewed event can be reopened. Annotations require a nonempty note.

## v0.3 station library

- Import accepts complete standard monthly minute grids, requiring LR0001 and LR0100. LR0300/LR4000 are validated when present; unknown logical records are preserved unchanged, not certified. Files with missing timestamp rows must first be repaired by the producer using explicit BSRN missing values (no silent timestamp shifts).
- Each source is content-addressed by station/month and decompressed SHA-256; different revisions are distinct workspaces. Original bytes are retained, and numeric missing codes are converted to NaN field by field before automated QC. The catalogue summary cache is derived from journal revisions, not authoritative.
- `Download` uses existing upstream record serialization, applies effective QC state and preserves unrelated metadata. LR0100 and LR0300 are the editable records; LR4000 and other blocks are carried through unchanged. The source LR0001 version is not incremented automatically. The application does not submit data to AWI.
- Read-only executive and station-scoped operator access is enforced by the API, including history, raw source and exports. The optional authenticated profile configuration uses salted PBKDF2 hashes. Local CLI profiles do not protect against direct filesystem access.
- Graph axes have equal domains and the flag matrix always includes the same rows within a workspace/configuration. Layout depends on viewport and visible variables, not day contents.

## v0.4 missing-data semantics

Source missing values use the field-specific BSRN sentinel from `LR_SPECS`; they are normalized to NaN in the review view. The original station archive and snapshot on disk are not modified during reopening. `ReviewSession.flag_data()` provides the applicability-filtered flags, whereas `raw_data()` retains the upstream binary flags. A missing required input suppresses use of a flag in the automatic decision and anomaly queue, not its stored evidence. In monthly flags, each row counts unique minutes of its category; all percentages use 1,440 UTC minutes as denominator, and hover displays the number of minutes with usable flag inputs. Missing statistics (min/max/std) are counted separately from missing means. Original missing fields remain unchanged in a clean archive unless an otherwise present component is explicitly rejected as a whole.

The changed grouping may leave historical event references without a current anomaly; they are retained for audit. Re-examine the queue after upgrading older workspaces.

## Monthly overview, review layers and final check (v0.5)

See the [Studio README section](../README.md#interactive-quality-review--bsrn-studio-bsrnstudio) for the workflow and authentication configuration. Monthly and daily summaries distinguish original measurements, the automatic baseline (revision zero) and effective reviewed values. Availability denominators include all expected one-minute cells. Reported irradiation is partial observed energy (Wh/m²), not a full-day reconstruction. The new queue can filter and sort by priority, day/month, test, variable, status, duration or observed GHI; GHI is a proxy for investigation priority only. `INVESTIGATE_EVENT` changes workflow state but not measurement validity. Missing gaps are optional informational events; unlike unresolved automatic anomalies, they do not prevent day validation.

Final check is independent of the UI. Structural errors, unresolved automatic anomalies and unvalidated days block final archive export. Warnings require a justification tied to check evidence and the current revision; a subsequent journal event makes the acknowledgement stale. Post-QC reruns the upstream tests with the saved configuration on retained data where possible; the existing applicability-filtered flags cannot distinguish all upstream pass/not-applicable cases. A different upstream version is flagged. Draft archives must still be structurally valid. ReportLab PDF and standalone HTML reports describe a pinned revision, with component metrics, daily availability, outstanding automatic anomalies, audit trail and provenance. They can be downloaded before validation as progress reports.

## Scientific workspaces and version migration (v0.6)

The navigation separates Library, Overview, Review, Analysis, Versions and Reports & batch. Layout preferences are browser-local and never enter the audit journal. In Analysis, choose a UTC day overlay, solar geometry, health trends or existing scatter/statistics/flags. Diagnostics are read-only; click a solar point or use Review selection to return to the editor.

The version service compares full stored minute rows (NaN equals NaN), QC provenance, snapshot schema and original metadata blocks (LR0001 version number excepted). Only compatible effective manual decisions, with no target manual decision, can be transferred; the exact per-variable minute runs and source workspace/revision/digest are stored in one atomic TRANSFER event. Changed source measurements are never replaced. This event is reversible and invalidates affected day approvals. A source must have original archive metadata to be eligible. Comparison and transfer are restricted to the same station and month. New QC algorithms with temporal context beyond the stored row require a separate transfer compatibility review.

### New API endpoints

- `GET /api/versions?workspace=TARGET&source=SOURCE&source_revision=N&revision=M` — compare immutable snapshots and preview transfer.
- `GET /api/versions/day?workspace=TARGET&source=SOURCE&source_revision=N&revision=M&day=YYYY-MM-DD&variable=ghi` — source and target mean overlays and difference.
- `POST /api/versions/transfer?workspace=TARGET` — source, source_revision, revision, digest, operator. Server verifies expected revisions, role and evidence; records one event.
- `GET /api/neighbouring?workspace=ID&revision=N&days=YYYY-MM-DD,YYYY-MM-DD&variable=ghi&layer=effective` — up to seven days.
- `GET /api/solar?workspace=ID&revision=N&day=YYYY-MM-DD&scope=day&variable=ghi&layer=raw` — solar angles, selected component, applicable flags and optional clear-sky ratio.
- `GET /api/instrument-health?workspace=ID` — one source version per month for the selected station.
- `POST /api/batch/reports` — JSON `{"items":[{"id":"WORKSPACE_ID","revision":0}],"format":"html"}`; ZIP of up to 24 revision-pinned reports.

All POST requests require the existing Studio session token. The authenticated operator identity is enforced by the server. Existing source archives remain immutable. The new journal event cannot be replayed by old Studio releases, so do not downgrade after migration.
