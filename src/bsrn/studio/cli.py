"""CLI: open a workspace, import an upstream archive or start a demo."""
import argparse
import threading
import webbrowser
from pathlib import Path
from bsrn.review import ReviewSession


def serve(session=None, port=8765, open_browser=True, *, library=None, profiles=None):
    import uvicorn
    from .app import create_app
    if open_browser:
        threading.Timer(1, lambda: webbrowser.open(f'http://127.0.0.1:{port}')).start()
    uvicorn.run(create_app(session,library=library,profiles=profiles), host='127.0.0.1', port=port)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    from . import __version__
    p.add_argument('--version',action='version',version='BSRN Studio '+__version__)
    p.add_argument('source',nargs='?',help='BSRN .dat.gz or existing workspace')
    p.add_argument('--workspace',type=Path)
    p.add_argument('--library',type=Path,help='Persistent station/month library (default ~/.bsrn/studio)')
    p.add_argument('--station',help='Restrict this local profile to one station')
    p.add_argument('--role',choices=['owner','operator','executive'],default=None)
    p.add_argument('--users',type=Path,help='Optional authenticated operator/executive profiles JSON')
    p.add_argument('--operator',help='Fixed operator identity for this local profile')
    p.add_argument('--adopt',type=Path,action='append',default=[],help='Copy legacy workspace into library')
    p.add_argument('--demo',action='store_true')
    p.add_argument('--clear-sky',default=None,help='Optional upstream model; may require network access')
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--no-browser',action='store_true')
    a=p.parse_args(argv)
    if a.users or a.library or a.station or a.role or a.adopt or (not a.demo and not a.workspace and (not a.source or not Path(a.source).is_dir())):
        from .library import Library
        lib=Library(a.library or Path.home()/'.bsrn/studio',station=a.station,role=a.role or ('operator' if a.station else 'owner'),operator=a.operator,clear_sky=a.clear_sky)
        for path in a.adopt: lib.adopt(path)
        if a.demo:
            from .demo import demo
            from tempfile import TemporaryDirectory
            with TemporaryDirectory() as tmp:
                s=demo(Path(tmp)/'demo'); lib.adopt(s.root)
        if a.source:
            path=Path(a.source)
            if path.is_dir(): lib.adopt(path)
            else: lib.import_archive(path.name,path.read_bytes())
        profiles=None
        if a.users:
            from .auth import Profiles
            profiles=Profiles(lib,a.users)
        serve(port=a.port,open_browser=not a.no_browser,library=lib,profiles=profiles); return
    if a.demo:
        from .demo import demo
        w=a.workspace or Path('bsrn-demo')
        session=ReviewSession.open(w) if w.exists() else demo(w)
    elif a.source and Path(a.source).is_dir(): session=ReviewSession.open(a.source)
    elif a.source and a.workspace:
        from .archives import read_dataset, unpack
        from bsrn.review.adapters import from_dataset
        path=Path(a.source); ds,_=read_dataset(path.name,unpack(path.name,path.read_bytes()))
        session=from_dataset(ds,a.workspace,clear_sky=a.clear_sky)
    else: p.error('Provide --demo, an existing workspace, or an archive with --workspace')
    serve(session,a.port,not a.no_browser)

if __name__=='__main__': main()
