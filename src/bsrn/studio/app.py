"""Local-only API, serving all graphical assets without external CDNs."""
from pathlib import Path
import json
import secrets
import gzip
import asyncio

import numpy as np
import pandas as pd
from bsrn.review.session import Conflict, NoChange, REASONS, iso, utc
from bsrn.review.flags import registry

# Declared here because the system tables (Windows registry, /etc/mime.types) vary:
# browsers refuse ES modules served as text/plain. Every asset suffix must be listed.
MEDIA_TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
               '.css': 'text/css; charset=utf-8', '.webp': 'image/webp'}


def create_app(session=None, *, library=None, profiles=None):
    from fastapi import FastAPI, Request, UploadFile, File
    from fastapi.responses import FileResponse, JSONResponse, Response
    from fastapi.staticfiles import StaticFiles
    from plotly.offline import get_plotlyjs
    from .library import Forbidden
    from .archives import MAX_BYTES, clean_archive
    from .quality import monthly_overview, component_stats, final_check
    from .reports import report_data, html_report, pdf_report
    from starlette.concurrency import run_in_threadpool
    from . import __version__, metadata
    from bsrn.archive.header import RAW_VERSION, field_specs
    app = FastAPI(title='BSRN Quality Studio', version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    assets = Path(__file__).parent / 'assets'
    token = secrets.token_urlsafe(32)
    library_gate = asyncio.Lock()

    class Assets(StaticFiles):
        def file_response(self, full_path, *args, **kwargs):
            response = super().file_response(full_path, *args, **kwargs)
            if 'content-type' in response.headers:  # absent from 304 responses
                response.headers['content-type'] = MEDIA_TYPES.get(Path(full_path).suffix.lower(), 'application/octet-stream')
            return response

    app.mount('/assets', Assets(directory=str(assets)), name='assets')

    @app.middleware('http')
    async def local_guard(request, call_next):
        host = request.headers.get('host','').split(':')[0]
        if host not in ('127.0.0.1','localhost','testserver'):
            return JSONResponse({'error':'Local access only'}, status_code=403)
        request.state.library=library
        if profiles is not None:
            request.state.library=await run_in_threadpool(profiles.authenticate,request.headers.get('authorization',''))
            if request.state.library is None:
                return JSONResponse({'error':'Authentication required'},status_code=401,headers={'WWW-Authenticate':'Basic realm="BSRN Studio"','Cache-Control':'no-store'})
        if request.method in ('POST','PUT','PATCH','DELETE') and request.headers.get('x-studio-token') != token:
            return JSONResponse({'error':'Invalid session token'}, status_code=403)
        # Prevent concurrent library writes/reads from racing with workspace removal.
        if request.state.library is not None and request.url.path.startswith('/api/'):
            async with library_gate:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({'error':str(exc)},status_code=400)

    @app.exception_handler(NoChange)
    async def no_change(request, exc):
        return JSONResponse({'error':str(exc), 'code':'NO_CHANGE'},status_code=422)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({'error':str(exc)},status_code=409)

    @app.exception_handler(Forbidden)
    async def forbidden(request, exc):
        return JSONResponse({'error':str(exc)},status_code=403)

    def workspace(request, write=False):
        library=request.state.library
        if library is None:
            if session is None: raise ValueError('No workspace')
            return session
        return library.get(request.query_params.get('workspace'),write=write)

    def archive_source(request, s):
        lib=request.state.library
        if lib is None or not (s.root/'source.json').is_file(): return None
        return lambda: lib.source(request.query_params.get('workspace'))

    from .analysis import compare_versions, transfer_versions, instrument_month, neighbouring, solar

    @app.get('/api/versions')
    def versions(request: Request, source: str, source_revision: int, revision: int):
        lib=request.state.library
        if lib is None: raise ValueError('Library required')
        return compare_versions(lib,source,request.query_params.get('workspace'),source_revision,revision)[0]

    @app.get('/api/versions/day')
    def version_day(request: Request, source: str, source_revision: int, revision: int, day: str, variable: str):
        lib=request.state.library
        if lib is None: raise ValueError('Library required')
        target=workspace(request); old=lib.get(source)
        if source==request.query_params.get('workspace') or any(old.manifest[k]!=target.manifest[k] for k in ('station','start','end')):
            raise ValueError('Choose distinct versions of the same station and UTC month')
        if variable not in set(old.variables)|set(target.variables): raise ValueError('Unknown component')
        old.history(source_revision); target.history(revision)
        start=utc(day+'T00:00:00Z')
        if start not in target._raw.index: raise ValueError('Day outside workspace')
        a=neighbouring(old,source_revision,[day],variable,'raw')['days'][0] if variable in old.variables else {'values':[None]*1440}
        b=neighbouring(target,revision,[day],variable,'raw')['days'][0] if variable in target.variables else {'values':[None]*1440}
        return dict(day=day,variable=variable,source=a['values'],target=b['values'],delta=[y-x if x is not None and y is not None else None for x,y in zip(a['values'],b['values'])])

    @app.post('/api/versions/transfer')
    async def transfer(request: Request):
        lib=request.state.library
        if lib is None: raise ValueError('Library required')
        body=await request.json()
        if not isinstance(body,dict) or set(body)!={'source','source_revision','revision','digest','operator'}: raise ValueError('Invalid transfer payload')
        return await run_in_threadpool(transfer_versions,lib,body['source'],request.query_params.get('workspace'),body['source_revision'],body['revision'],body['digest'],lib.operator or body['operator'])

    @app.get('/api/instrument-health')
    def health(request: Request):
        s=workspace(request); lib=request.state.library
        if lib is None: return dict(months=[instrument_month(s,len(s.history()))])
        current=request.query_params.get('workspace'); chosen={}
        for row in lib.catalogue():
            if row['station']==s.manifest['station']:
                chosen[row['month']]=row
        row=next(x for x in lib.catalogue() if x['id']==current); chosen[row['month']]=row
        return dict(months=[dict(instrument_month(lib.get(x['id']),x['revision']),id=x['id'],filename=x['filename'],hash=(x['content_sha256'] or x['id'])[:12]) for x in sorted(chosen.values(),key=lambda x:x['month'])])

    @app.get('/api/neighbouring')
    def neighbours(request: Request, revision: int, days: str, variable: str, layer: str='raw'):
        s=workspace(request); s.history(revision)
        return neighbouring(s,revision,days.split(','),variable,layer)

    @app.get('/api/solar')
    def solar_data(request: Request, revision: int, day: str, scope: str='day', variable: str='ghi', layer: str='raw'):
        s=workspace(request); s.history(revision)
        return solar(s,revision,day,scope,variable,layer)

    def header_source(request, s):
        source=archive_source(request,s)
        if source is None: raise ValueError('No original BSRN archive attached to this workspace: metadata cannot be edited')
        return source

    @app.get('/api/metadata/specs')
    def metadata_specs(): return field_specs()

    @app.get('/api/metadata')
    def metadata_state(request: Request, revision: int):
        s=workspace(request)
        return metadata.describe(s,header_source(request,s),s.history(revision))

    @app.get('/api/metadata/from')
    def metadata_from(request: Request, source: str, record: str):
        """Current content of a record in another month of the same station."""
        s=workspace(request); lib=request.state.library
        if lib is None: raise ValueError('Library required')
        other=lib.get(source)
        if other.manifest['station']!=s.manifest['station']: raise ValueError('Choose a file of the same station')
        rows=metadata.describe(other,lambda: lib.source(source),other.history())['records']
        fields=next((r['fields'] for r in rows if r['code']==record),None)
        if fields is None: raise ValueError(f'LR{record} is absent or unreadable in this file')
        return dict(record=record,fields=fields)

    def metadata_body(body, keys):
        if not isinstance(body,dict) or set(body)!=keys: raise ValueError('Invalid metadata payload')
        return body

    @app.post('/api/metadata/preview')
    async def metadata_preview(request: Request):
        s=workspace(request); body=metadata_body(await request.json(),{'record','fields'})
        return await run_in_threadpool(metadata.preview,s,header_source(request,s),s.history(),body['record'],body['fields'])

    @app.post('/api/metadata')
    async def metadata_save(request: Request):
        s=workspace(request,write=True); lib=request.state.library
        body=metadata_body(await request.json(),{'record','fields','comment','operator','expected_revision'})
        return await run_in_threadpool(lambda: metadata.save(s,header_source(request,s),body['record'],body['fields'],comment=body['comment'],
            operator=(lib.operator if lib and lib.operator else body['operator']),expected_revision=body['expected_revision']))

    @app.post('/api/versions/create')
    async def create_version(request: Request):
        lib=request.state.library
        if lib is None: raise ValueError('Library required')
        body=metadata_body(await request.json(),{'version','operator','expected_revision'})
        return await run_in_threadpool(lambda: lib.create_version(request.query_params.get('workspace'),body['version'],
            expected_revision=body['expected_revision'],operator=lib.operator or body['operator']))

    @app.post('/api/batch/reports')
    async def batch_reports(request: Request):
        import io, zipfile
        lib=request.state.library
        if lib is None: raise ValueError('Library required')
        body=await request.json()
        if not isinstance(body,dict) or set(body)!={'items','format'} or body['format'] not in ('html','pdf') or not isinstance(body['items'],list) or not 1<=len(body['items'])<=24: raise ValueError('Select 1–24 workspaces and a report format')
        def generate():
            selected=[]; seen=set()
            for item in body['items']:
                if not isinstance(item,dict) or set(item)!={'id','revision'} or not isinstance(item['id'],str) or type(item['revision']) is not int or item['id'] in seen: raise ValueError('Invalid or duplicate workspace')
                seen.add(item['id']); s=lib.get(item['id']); events=s.history(item['revision']); selected.append((item,s,events))
            out=io.BytesIO()
            with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
                for item,s,events in selected:
                    meta=lib.source(item['id'])[0] if (s.root/'source.json').exists() else None
                    r=report_data(s,events,meta); fmt=body['format']; name=f"{r['station'].lower()}-{r['month']}-{item['id'][:12]}-r{item['revision']}.{fmt}"
                    z.writestr(name,html_report(r) if fmt=='html' else pdf_report(r))
                z.writestr('manifest.json',json.dumps(body,indent=2))
            return out.getvalue()
        result=await run_in_threadpool(generate)
        return Response(result,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="bsrn-quality-reports.zip"'})

    @app.get('/api/monthly-overview')
    def overview(request: Request, revision: int):
        s=workspace(request)
        return monthly_overview(s,s.history(revision))

    @app.get('/api/final-check')
    def readiness(request: Request, revision: int):
        s=workspace(request)
        result,_=final_check(s,s.history(revision),archive_source(request,s))
        return result

    @app.post('/api/final-ack')
    async def acknowledge(request: Request):
        s=workspace(request,write=True)
        lib=request.state.library
        body=await request.json()
        if not isinstance(body,dict) or set(body)!={'expected_revision','comment','operator','check_digest'}:
            raise ValueError('Invalid acknowledgement payload')
        if body['expected_revision']!=len(s.history()): raise Conflict('Current revision changed; rerun final check')
        events=s.history(body['expected_revision'])
        result,_=await run_in_threadpool(final_check,s,events,archive_source(request,s))
        if result['blocked'] or not result['warnings'] or result['acknowledged'] or result['check_digest']!=body['check_digest']:
            raise ValueError('Acknowledgement not applicable; rerun final check')
        return s.append('ACK_FINAL_CHECK',operator=(lib.operator if lib and lib.operator else body['operator']),
                        expected_revision=body['expected_revision'],comment=body['comment'],check_digest=result['check_digest'])

    @app.get('/api/report')
    def report(request: Request, revision: int, format: str='html'):
        s=workspace(request); events=s.history(revision)
        if format not in ('html','pdf'): raise ValueError('Unknown report format')
        source=archive_source(request,s); meta=source()[0] if source else None
        r=report_data(s,events,meta)
        body=html_report(r) if format=='html' else pdf_report(r)
        filename=f"{r['station'].lower()}-{r['month']}-r{revision}-quality-report.{format}"
        return Response(body,media_type='text/html' if format=='html' else 'application/pdf',headers={'Content-Disposition':f'attachment; filename="{filename}"','X-BSRN-Revision':str(revision)})

    @app.get('/api/library')
    def catalogue(request: Request):
        library=request.state.library
        if library is None:
            return dict(token=token,legacy=True,role='owner',writable=True,workspaces=[])
        return dict(token=token,legacy=False,role=library.role,station=library.station,
                    writable=library.writable(),operator=library.operator,workspaces=library.catalogue())

    @app.delete('/api/library/{workspace_id}')
    def delete_workspace(workspace_id: str, request: Request, revision: int, dataset_id: str):
        library=request.state.library
        if library is None or not library.writable(): raise Forbidden('Deletion not permitted')
        current=request.query_params.get('workspace')
        result=library.delete(workspace_id, expected_revision=revision, dataset_id=dataset_id)
        result['current_deleted'] = workspace_id == current
        return result

    @app.post('/api/library/delete-station')
    async def delete_station(request: Request):
        library=request.state.library
        if library is None or not library.writable(): raise Forbidden('Deletion not permitted')
        body=await request.json()
        if not isinstance(body,dict) or set(body)!={'station','workspaces'}: raise ValueError('Invalid deletion payload')
        return await run_in_threadpool(lambda: library.delete_station(body['station'],expected=body['workspaces']))

    @app.post('/api/import')
    async def upload(request: Request, files: list[UploadFile] = File(...)):
        library=request.state.library
        if library is None or not library.writable(): raise Forbidden('Import not permitted')
        if len(files)>24: raise ValueError('Import at most 24 files at once')
        results=[]
        for f in files:
            try:
                payload=await f.read(MAX_BYTES+1)
                result=await run_in_threadpool(library.import_archive,f.filename,payload)
                results.append(result)
            except (ValueError, Forbidden, OSError, ImportError) as exc:
                results.append(dict(filename=f.filename,status='rejected',error=str(exc)))
            finally: await f.close()
        return dict(results=results)

    @app.get('/api/archive')
    def export_archive(request: Request, revision: int, draft: bool = False, format: str = 'gz'):
        library=request.state.library
        if library is None: raise ValueError('Import the original archive in the library first')
        s=workspace(request); events=s.history(revision)
        if format not in ('dat','gz','original'): raise ValueError('Unknown archive format')
        meta,payload=library.source(request.query_params.get('workspace'))
        if format=='original':
            name=meta['filename']; result=payload
        else:
            if not draft:
                if meta.get('source_version')==RAW_VERSION: raise ValueError('Raw data (v0) cannot be published: create version 1 from Finalize & Export')
                check,raw=final_check(s,events,archive_source(request,s))
                if not check['archive_ready']:
                    raise ValueError('Final export blocked: run Final quality check, resolve blockers and acknowledge scientific warnings, or explicitly export a draft')
                result=gzip.compress(raw,mtime=0) if format=='gz' else raw
            else:
                result=clean_archive(s,meta['filename'],payload,revision,compressed=format=='gz')
            name=meta['filename'].lower().removesuffix('.gz')+('.gz' if format=='gz' else '')
        # BSRN filenames must remain canonical for the upstream reader; draft/revision
        # are communicated by the UI and response headers, not by corrupting the filename.
        return Response(result,media_type='application/gzip' if name.lower().endswith('.gz') else 'application/octet-stream',headers={'Content-Disposition':f'attachment; filename="{name}"','X-BSRN-Revision':str(revision),'X-BSRN-Draft':str(draft).lower()})

    @app.get('/')
    def index(): return FileResponse(assets/'index.html',media_type=MEDIA_TYPES['.html'])

    @app.get('/plotly.js')
    def plotly(): return Response(get_plotlyjs(),media_type='text/javascript',headers={'Cache-Control':'max-age=86400'})

    @app.get('/api/state')
    def state(request: Request):
        library=request.state.library
        session=workspace(request)
        events = session.history(); active = session._active(events)
        from . import __version__
        from .evidence import available
        return dict(manifest=session.manifest, revision=len(events), variables=session.variables,
                    flags=session.flags, registry=registry(session.flags, session.variables), diagnostics=available(session.manifest),
                    reasons=REASONS, days=session.summary(events), queue=session.queue(events=events),
                    monthly_quality=session.monthly_quality(events), history=[dict(e,active=active.get(e['revision'])) for e in events],
                    token=token, writable=library is None or library.writable(), version=__version__)

    @app.get('/api/day/{day}')
    def day_data(day: str, request: Request):
        session=workspace(request)
        start = utc(day+'T00:00:00Z'); end=start+pd.Timedelta(days=1)
        if start not in session._raw.index: raise ValueError('Day outside workspace')
        events=session.history(); raw=session._raw.loc[(session._raw.index>=start)&(session._raw.index<end)]
        states,manual=session._projection(events)
        # Only materialize means for the requested day; do not copy all monthly statistics.
        eff=raw[session.variables].mask(states.loc[raw.index].isin(['INVALID','MISSING']))
        auto=raw[session.variables].mask(session._auto.loc[raw.index].isin(['INVALID','MISSING']))
        comparison=component_stats(raw[session.variables],auto[session.variables],eff[session.variables],manual.loc[raw.index])
        def columns(df): return {c: json.loads(df[c].replace([np.inf,-np.inf],np.nan).to_json(orient='values',double_precision=15)) for c in df}
        from .evidence import diagnostics
        return dict(revision=len(events),day=day,time=[iso(t) for t in raw.index],raw=columns(raw),effective=columns(eff[session.variables]),
                    diagnostics=diagnostics(raw,session.manifest,session.flags), ledger=session.manual_flags(events,day=day),
                    qc_flags=columns(session._qc_flags.loc[raw.index]), states=columns(states.loc[raw.index]),manual=columns(manual.loc[raw.index]), automatic=columns(auto[session.variables]), comparison=comparison)

    @app.post('/api/action')
    async def action(request: Request):
        library=request.state.library
        session=workspace(request,write=True)
        body=await request.json()
        allowed={'action','operator','expected_revision','selection','reason','comment','target','day','event_id','event_ids','review_origin','automatic_test','replaces'}
        if not isinstance(body,dict) or not {'action','operator','expected_revision'} <= body.keys() or not body.keys() <= allowed:
            raise ValueError('Invalid action payload')
        if str(body['action']).upper()=='ACK_FINAL_CHECK': raise ValueError('Use final check acknowledgement endpoint')
        if library is not None and library.operator: body['operator']=library.operator
        try: return session.append(**body)
        except (KeyError,TypeError) as e: raise ValueError('Malformed action') from e

    @app.get('/api/export.csv')
    def export_csv(request: Request, revision: int, draft: bool = False):
        session=workspace(request)
        events=session.history(revision)
        if revision != len(events): raise ValueError('Unknown revision')
        if not draft and not all(d['validated'] for d in session.summary(events)):
            raise ValueError('Not all days validated; export explicitly as draft')
        df=session._effective(events)
        return Response(df.to_csv(index_label='timestamp',lineterminator='\n'),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="bsrn-r{revision}.csv"'})

    @app.get('/api/history.json')
    def export_history(request: Request):
        session=workspace(request)
        return JSONResponse(dict(manifest=session.manifest,events=session.history()),headers={'Content-Disposition':'attachment; filename="review-history.json"'})

    return app
