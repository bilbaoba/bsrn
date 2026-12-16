"""Browser workflow tests of the Studio frontend (headless Chromium via Playwright).

Skipped when Playwright or its Chromium build is not installed. They exercise the
real ES modules against the real API: navigation, automatic review (override,
restore, mark reviewed, validate day), manual flags (create, edit, delete), the
preservation of zoom and selection across modes, metadata editing and the creation
of a data version, with no console error.
"""
import contextlib
import socket
import threading
import time

import pytest

pytest.importorskip('fastapi')
pytest.importorskip('plotly')
uvicorn = pytest.importorskip('uvicorn')
sync_api = pytest.importorskip('playwright.sync_api')

from bsrn.studio import create_app
from bsrn.studio.demo import demo
from bsrn.studio.library import Library


@pytest.fixture(scope='module')
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as error:  # browser binary or system libraries missing
            pytest.skip(f'Chromium unavailable: {error}')
        yield b
        b.close()


@contextlib.contextmanager
def serve(app):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(.05)
    yield f'http://127.0.0.1:{port}'
    server.should_exit = True
    thread.join(10)


@pytest.fixture
def studio(tmp_path):
    with serve(create_app(demo(tmp_path / 'demo'))) as url:
        yield url


def new_page(browser):
    pg = browser.new_page(viewport={'width': 1600, 'height': 900}, accept_downloads=True)
    pg.errors = []
    pg.on('console', lambda m: m.type == 'error' and pg.errors.append(m.text))
    pg.on('pageerror', lambda e: pg.errors.append(str(e)))
    return pg


@pytest.fixture
def page(browser, studio):
    pg = new_page(browser)
    pg.goto(studio + '/#/monthly')
    pg.wait_for_selector('.matrixCard')
    yield pg
    assert pg.errors == []
    pg.close()


def settle(pg, rev=None):
    if rev is not None:
        pg.wait_for_function(f"/Revision\\s*r{rev}\\b/i.test(document.querySelector('.contextBar').innerText)")
    pg.wait_for_function("!document.querySelector('.savedState.busy')")
    pg.wait_for_timeout(150)


def open_day(pg, day):
    """Open a day and wait for its own chart (the previous day stays drawn while loading)."""
    pg.evaluate(f'location.hash = "#/daily/{day}"')
    pg.wait_for_function(f"document.querySelector('.chart')?._fullLayout?.xaxis.range[0].startsWith('{day}')")


def test_every_view_renders(page):
    for route, selector in [('#/library', '#view .card'), ('#/monthly', '.matrix .cell'), ('#/daily/2026-06-02', '.chart .main-svg'),
                            ('#/finalize', '.checkList li'), ('#/analysis', '.analysisChart .main-svg'), ('#/versions', '.emptyState, .versionsBody')]:
        page.evaluate(f'location.hash = "{route}"')
        page.wait_for_selector(selector)


def test_automatic_review_by_exception(page):
    page.locator('button:has-text("Continue with")').click()
    insp = page.locator('.inspectorBody')
    insp.locator('.testRow').first.wait_for()
    assert page.evaluate('location.hash') == '#/daily/2026-06-02'
    # Override needs a reason; restore returns to the automatic result.
    insp.locator('select[aria-label=Reason]').select_option('OTHER')
    insp.locator('button.override').click(); settle(page, 1)
    assert 'overridden' in insp.locator('.layers').inner_text()
    insp.locator('button:has-text("Restore")').click(); settle(page, 2)
    assert 'overridden' not in insp.locator('.layers').inner_text()
    # The day cannot be validated while anomalies are open.
    assert page.locator('button.validate').is_disabled()
    insp.locator('button:has-text("Mark reviewed & next")').click(); settle(page, 3)
    insp.locator('button:has-text("Mark reviewed & next")').click(); settle(page, 4)
    assert page.evaluate('location.hash') == '#/daily/2026-06-02'  # stays to validate
    page.locator('button.validate').click(); settle(page, 5)
    assert page.locator('.dayState.validated').is_visible()


def test_manual_flag_lifecycle_and_mode_switch(page):
    open_day(page, '2026-06-03')
    page.locator('.dayToolbar button:has-text("3 h")').click()
    before = page.evaluate('document.querySelector(".chart")._fullLayout.xaxis.range')
    page.keyboard.press('m')
    page.wait_for_selector('.inspector .flagForm')
    assert page.evaluate('document.querySelector(".chart")._fullLayout.xaxis.range') == before
    insp = page.locator('.inspectorBody')
    insp.locator('input[aria-label="Start (UTC)"]').fill('10:00')
    end = insp.locator('input[aria-label="End, included (UTC)"]')
    end.fill('11:30'); end.dispatch_event('change')
    insp.locator('button.varChip:has-text("DNI")').click()
    insp.locator('select[aria-label=Reason]').select_option('SHADING')
    insp.locator('button.primary').click(); settle(page, 1)
    ledger = page.locator('.queueItem.ledger')
    assert ledger.count() == 1 and 'Reject' in ledger.first.inner_text()
    # Edit: one atomic journal entry replacing the flag.
    ledger.first.click()
    insp.locator('.segmented button:has-text("Suspect")').click()
    insp.locator('button:has-text("Save changes")').click(); settle(page, 2)
    assert ledger.count() == 1 and 'Suspect' in ledger.first.inner_text()
    # Selection and variables survive a round trip through the automatic mode.
    ledger.first.click()
    page.keyboard.press('Escape'); insp.locator('button:has-text("Whole day")').click()
    page.keyboard.press('m'); page.keyboard.press('m')
    page.wait_for_selector('.inspector .flagForm')
    assert insp.locator('input[aria-label="Start (UTC)"]').input_value() == '00:00'
    # Delete undoes every version, so the original reject does not come back.
    ledger.first.click()
    insp.locator('button:has-text("Delete flag")').click()
    page.locator('dialog[open] button:has-text("Delete flag")').click(); settle(page, 4)
    assert ledger.count() == 0


def test_manual_flag_on_exact_points(page):
    open_day(page, '2026-06-04')
    page.locator('.dayToolbar button:has-text("1 h")').click()
    page.keyboard.press('m')
    page.wait_for_selector('.inspector .flagForm')
    page.keyboard.press('x')
    page.wait_for_timeout(300)
    box = page.locator('.chart .nsewdrag').first.bounding_box()  # main shortwave panel
    x0, x1 = box['x'] + box['width'] * .40, box['x'] + box['width'] * .45
    page.mouse.move(x0, box['y'] + 2); page.mouse.down()
    page.mouse.move(x1, box['y'] + box['height'] - 2, steps=8); page.mouse.up()
    insp = page.locator('.inspectorBody')
    insp.locator('h3:has-text("Exact points")').wait_for()
    insp.locator('select[aria-label=Reason]').select_option('OBSTRUCTION')
    insp.locator('button.primary').click(); settle(page, 1)
    entry = page.locator('.queueItem.ledger').first
    assert 'points' in entry.inner_text()
    # Editing keeps the exact points (no silent widening to an interval).
    entry.click()
    insp.locator('h3:has-text("Editing")').wait_for()
    assert 'Exact points' in insp.inner_text() or 'minutes picked' in insp.inner_text()
    insp.locator('.segmented button:has-text("Suspect")').click()
    insp.locator('button:has-text("Save changes")').click(); settle(page, 2)
    assert 'points' in page.locator('.queueItem.ledger').first.inner_text()


def drag(pg, start, end, day='2026-06-02'):
    """Horizontal drag on the main panel between two UTC times (HH:MM:SS)."""
    box = pg.locator('.chart .nsewdrag').first.bounding_box()
    x0, x1 = (box['x'] + pg.evaluate('t => document.querySelector(".chart")._fullLayout.xaxis.d2p(t)', f'{day} {t}') for t in (start, end))
    y = box['y'] + box['height'] / 2
    pg.mouse.move(x0, y); pg.mouse.down()
    pg.mouse.move(x1, y, steps=8); pg.mouse.up()
    pg.wait_for_timeout(200)


def bands(pg):
    """Time extent (HH:MM:SS) of the shaded bands of the main chart."""
    return [[x[11:19] for x in b] for b in pg.evaluate(
        'document.querySelector(".chart").layout.shapes.filter(s => s.type === "rect").map(s => [s.x0, s.x1])')]


def test_intervals_match_the_flagged_minutes(page):
    """A flag at 06:12 alone is the interval 06:12, never 06:12-06:13."""
    open_day(page, '2026-06-02')
    single = page.locator('.queueItem:has-text("06:12")')
    assert '06:12 UTC · 1 min' in single.inner_text()
    assert '08:45–08:56 UTC · 12 min' in page.locator('.queueItem:has-text("08:45")').inner_text()
    # The band covers the flag-strip cell, centred on the sample, and no other sample.
    single.click(); page.wait_for_timeout(300)
    assert bands(page) == [['06:11:30', '06:12:30']]
    page.locator('.dayToolbar button:has-text("1 h")').click()
    page.keyboard.press('m')
    page.wait_for_selector('.inspector .flagForm')
    page.keyboard.press('b'); page.wait_for_timeout(300)
    insp = page.locator('.inspectorBody')
    start, end = insp.locator('input[aria-label="Start (UTC)"]'), insp.locator('input[aria-label="End, included (UTC)"]')
    # A drag selects the samples inside the box; narrower than a minute, the nearest one.
    for a, b, expected in [('06:11:35', '06:12:25', ('06:12', '06:12')), ('06:12:10', '06:12:40', ('06:12', '06:12')),
                           ('06:10:30', '06:14:30', ('06:11', '06:14'))]:
        drag(page, a, b)
        assert (start.input_value(), end.input_value()) == expected
    # Typing the same start and end is a one-minute interval.
    start.fill('06:12'); start.dispatch_event('change')
    end.fill('06:12'); end.dispatch_event('change')
    assert '1 min ·' in insp.locator('.interval').inner_text()
    assert ['06:11:30', '06:12:30'] in bands(page)
    insp.locator('select[aria-label=Reason]').select_option('OTHER')
    insp.locator('button.primary').click(); settle(page, 1)
    assert '06:12 UTC · 1 cells' in page.locator('.queueItem.ledger').inner_text()
    event = page.evaluate("fetch('/api/history.json').then(r => r.json())")['events'][0]
    assert (event['selection']['start'][11:16], event['selection']['end'][11:16]) == ('06:12', '06:13')  # stored half-open
    assert event['affected_cells'] == 1
    # The last minute of the day stays on its own day.
    insp.locator('button:has-text("Whole day")').click()
    assert (start.input_value(), end.input_value()) == ('00:00', '23:59')


def test_metadata_editing_and_new_version(browser, tmp_path):
    pytest.importorskip('bsrn.dataset')
    from test_studio_metadata import raw_archive, review
    lib = Library(tmp_path / 'lib')
    session = lib.get(lib.import_archive('run0226.dat', raw_archive())['id'])
    with serve(create_app(library=lib)) as url:
        pg = new_page(browser)
        pg.goto(url)
        pg.locator('tr:has-text("2026-02") button:has-text("Open")').click()
        pg.wait_for_selector('.matrix')
        pg.evaluate('location.hash = "#/metadata"')
        pg.locator('.metaItem:has-text("LR0008")').click()
        pg.locator('.entryTabs button:has-text("82003")').click()
        model = pg.locator('.metaField:has-text("Model") input').first
        save = pg.locator('.metaFoot .save')
        assert model.input_value() == 'CH1'
        # An invalid value is explained next to its field and cannot be saved.
        model.fill('Modèle')
        pg.wait_for_selector('.metaField.error')
        assert save.is_disabled()
        # A draft survives a change of view.
        model.fill('CHP 1')
        pg.wait_for_function("!document.querySelector('.metaField.error')")
        pg.evaluate('location.hash = "#/monthly"'); pg.wait_for_selector('.matrix')
        pg.evaluate('location.hash = "#/metadata"')
        pg.locator('.metaItem:has-text("LR0008")').click()
        pg.locator('.entryTabs button:has-text("82003")').click()
        assert model.input_value() == 'CHP 1'
        save.click(); settle(pg, 1)
        event = session.history()[0]
        assert (event['action'], event['record'], event['fields']['instruments'][2]['model']) == ('METADATA', '0008', 'CHP 1')

        review(session)
        pg.reload()
        pg.evaluate('location.hash = "#/finalize"')
        pg.wait_for_selector('.readiness', timeout=60000)
        pg.locator('button:has-text("Acknowledge")').click()
        pg.locator('dialog textarea').fill('Synthetic data')
        pg.locator('dialog button:has-text("Acknowledge & save")').click()
        pg.locator('.createVersion:not([disabled])').click(timeout=60000)
        assert 'LR0008' in pg.locator('.versionDialog').inner_text()
        assert pg.locator('.versionNumber').input_value() == '1'
        pg.locator('.modalFoot .primary').click()
        pg.wait_for_selector('.versionDialog', state='detached', timeout=90000)
        pg.wait_for_function("document.querySelector('.contextBar').innerText.includes('(v1)')")
        assert [w['source_version'] for w in lib.catalogue()] == [0, 1]
        pg.wait_for_selector('.readiness', timeout=60000)
        assert pg.errors == []
        pg.close()
