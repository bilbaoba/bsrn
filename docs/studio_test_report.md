# Studio 1.1.0 — test report

## 1.1.0 (2026-12-15)

Environment: Linux, Python 3.14, pytest, installed Google Chrome driven by Playwright.

- `pytest tests`: **85 passed**, browser tests included. Google Chrome also requests `/favicon.ico`, which Studio does not provide; that request was stubbed because the browser tests allow no console error.
- `test_studio_platform.py` (12 tests) reproduces platform conditions on any system: journals closed before each move, Unicode paths, transient locks, byte order mark, wrong system media types, CRLF, port conflict, browser launch and Ctrl+C, WSL browser.
- Command line checked under an ASCII locale with a Unicode library path: start, browser launch, Ctrl+C, SIGTERM, port conflict.
- **Not run:** Windows, macOS and WSL themselves. The `studio` job of `.github/workflows/tests.yml` runs the suite on Windows, macOS and Linux (without the browser tests).

The rest of this page is the 1.0.0 report.

Environment: Linux (WSL), Python 3.12, repository `venv/` with the `studio` extra, pytest, httpx, Playwright with headless Chromium. Upstream `bsrn` 0.2.1 modules importable from the checkout, so the upstream-dependent tests run.

## Automated suite

`pytest -q`: **70 passed**, 0 skipped.

| File | Tests | Covers |
| --- | --- | --- |
| `test_correctness.py` | 10 | Upstream package |
| `test_studio_review.py` | 21 | Journal, replay, undo/redo, automatic scope, batch review, edits (`replaces`), ledger ownership, restore, projection cache vs full replay |
| `test_studio_evidence.py` | 19 | Diagnostics reproduce upstream flags exactly (synthetic day exercising every test); version gate; registry targets = upstream masking for each test |
| `test_studio_library.py` | 7 | Import, catalogue, permissions, deletion |
| `test_studio_quality.py` | 4 | Monthly overview, final check, reports |
| `test_studio_analysis.py` | 3 | Analysis endpoints |
| `test_studio_api.py` | 2 | Token, conflicts, no-op rejection, exports, local guard |
| `test_studio_browser.py` | 4 | Real interface in Chromium, with no console error allowed (details below) |

What the browser tests drive:

- every view renders;
- automatic review: Override, Restore, Mark reviewed, the day staying open, Validate day;
- manual flag lifecycle: create, edit, delete an edited flag;
- zoom and selection preserved across mode switches;
- manual flag on exact points, kept through an edit.

The browser tests are skipped when Playwright or Chromium is not installed.

## Manual browser checks

Screenshots at 1280×720, 1600×900 and 1920×1080 of every view:

- **Monthly Overview** fits one screen at 1920×1080 and at 1600×900.
- **Daily QC** keeps the charts as the main surface; the inspector can be collapsed or resized.
- **Diagnostics** were inspected on an upstream-QC workspace (limits, references, closure ratio, K indices and tracker indices).

## Not covered

- Real BSRN station archives and the cleaned-archive round-trip on a real final-ready file.
- Browsers other than Chromium, touch devices.
- Scientific acceptance of the review workflow by BSRN operators.
