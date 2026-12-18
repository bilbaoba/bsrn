"""Persistent station/month/version catalogue. Workspaces remain independently portable."""
from pathlib import Path
import gzip
import hashlib
import re
import shutil
import sqlite3
import threading
from contextlib import closing
from functools import lru_cache
from bsrn.review import ReviewSession
from . import archives
from .files import move_folder, read_json, staging, write_json


class Forbidden(PermissionError): pass


class Library:
    def __init__(self, root, *, station=None, role='owner', operator=None, clear_sky=None):
        if role not in ('owner','operator','executive'): raise ValueError('Unknown profile')
        if role=='operator' and not station: raise ValueError('Station profile requires a station code')
        if station and not re.fullmatch('[A-Za-z]{3}',station): raise ValueError('Invalid station code')
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self.station=station.upper() if station else None
        self.role=role; self.operator=operator; self.clear_sky=clear_sky; self.lock=threading.RLock()

    def permitted(self,station): return self.station is None or station==self.station
    def writable(self): return self.role!='executive'
    def guard(self,station,write=False):
        if not self.permitted(station) or (write and not self.writable()): raise Forbidden('Station or action not permitted for this profile')

    def paths(self):
        return sorted(p for p in self.root.iterdir() if p.is_dir() and re.fullmatch('[0-9a-f]{64}',p.name) and (p/'manifest.json').is_file())

    @lru_cache(maxsize=3)
    def _open(self,key): return ReviewSession.open(self.root/key)

    def get(self,key,write=False):
        if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key): raise ValueError('Select a workspace')
        p=self.root/key
        if p.is_symlink() or not (p/'manifest.json').is_file(): raise ValueError('Unknown workspace')
        m=read_json(p/'manifest.json'); self.guard(m['station'],write)
        return self._open(key)

    def source(self,key):
        s=self.get(key); p=s.root/'source.json'
        if not p.is_file(): raise ValueError('No original archive attached to this workspace')
        meta=read_json(p); data=(s.root/'source.bin').read_bytes()
        if hashlib.sha256(data).hexdigest()!=meta['file_sha256']: raise ValueError('Original archive integrity check failed')
        raw=archives.unpack(meta['filename'],data)
        station,year,month,_=archives.identity(meta['filename'])
        if hashlib.sha256(raw).hexdigest()!=meta['content_sha256'] or station!=s.manifest['station'] or f'{year}-{month:02d}'!=s.manifest['start'][:7]:
            raise ValueError('Original archive content or identity integrity check failed')
        return meta,data

    def _catalogue_summary(self,p,m):
        # Cheap revision lookup lets large catalogues avoid reopening every snapshot.
        with closing(sqlite3.connect(str(p/'review.sqlite'))) as db:
            revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM events').fetchone()[0]
        cache=p/'catalogue-summary.json'
        try:
            row=read_json(cache)
            if row.get('quality_schema')==2 and row['revision']==revision and row['dataset_id']==m['dataset_id']:
                return row
        except (OSError,ValueError,KeyError,TypeError): pass
        s=self.get(p.name); events=s.history(); days=s.summary(events)
        row=dict(quality_schema=2,dataset_id=m['dataset_id'],revision=len(events),days=len(days),validated=sum(d['validated'] for d in days),pending=sum(d['pending'] for d in days))
        try: write_json(cache,row)
        except OSError: pass  # optional cache: read-only library, or file being read on Windows
        return row

    def catalogue(self):
        rows=[]
        for p in self.paths():
            if p.is_symlink(): continue
            m=read_json(p/'manifest.json')
            if not self.permitted(m['station']): continue
            summary=self._catalogue_summary(p,m)
            meta=read_json(p/'source.json') if (p/'source.json').exists() else {}
            rows.append(dict(id=p.name,dataset_id=m['dataset_id'],station=m['station'],station_name=meta.get('station_name',m['station']),month=m['start'][:7],filename=meta.get('filename','Legacy workspace'),source_version=meta.get('source_version'),parent=meta.get('parent'),revision=summary['revision'],days=summary['days'],validated=summary['validated'],pending=summary['pending'],archive=bool(meta),content_sha256=meta.get('content_sha256'),imported_at=m['created_at']))
        return sorted(rows,key=lambda x:(x['station'],x['month'],x['imported_at']),reverse=False)

    def import_archive(self,name,payload,*,parent=None,prepare=None):
        """Validate an archive and create its workspace. A version created by Studio has a
        ``parent`` and a ``prepare`` callable, which starts its journal before it is listed."""
        station,year,month,_=archives.identity(name); self.guard(station,True)
        raw=archives.unpack(name,payload)
        key=hashlib.sha256(f'{station}:{year}:{month}:'.encode()+raw).hexdigest()
        with self.lock:
            if (self.root/key).exists():
                self.get(key,True)
                meta,_=self.source(key)
                if meta['content_sha256']!=hashlib.sha256(raw).hexdigest():
                    raise ValueError('Existing workspace content hash mismatch')
                return dict(id=key,status='existing',filename=name,content_sha256=meta['content_sha256'])
            previous=any(w['station']==station and w['month']==f'{year}-{month:02d}' for w in self.catalogue())
            ds,info=archives.read_dataset(name,raw)
            from bsrn.review.adapters import from_dataset
            with staging(self.root,'.import-') as tmp:
                stage=tmp/'workspace'
                from_dataset(ds,stage,clear_sky=self.clear_sky) if self.clear_sky else from_dataset(ds,stage)
                carried=prepare(ReviewSession.open(stage)) if prepare else None
                (stage/'source.bin').write_bytes(payload)
                write_json(stage/'source.json',dict(info,**({'parent':parent} if parent else {}),filename=name,file_sha256=hashlib.sha256(payload).hexdigest(),content_sha256=hashlib.sha256(raw).hexdigest()),indent=2)
                try:
                    move_folder(stage,self.root/key)
                except OSError:
                    if not (self.root/key).exists(): raise
                    self.get(key,True); meta,_=self.source(key)
                    if meta['content_sha256']!=hashlib.sha256(raw).hexdigest(): raise ValueError('Existing workspace content hash mismatch')
                    return dict(id=key,status='existing',filename=name,content_sha256=meta['content_sha256'])
            return dict(id=key,status='imported',filename=name,validation=info,distinct_version=previous,content_sha256=hashlib.sha256(raw).hexdigest(),**({'carried':carried} if parent else {}))

    def create_version(self,key,version,*,expected_revision,operator):
        """Write the reviewed data and edited metadata as a new, higher data version."""
        from bsrn.archive.header import rewrite
        from bsrn.review.session import Conflict
        from .quality import final_check
        from .versions import carry_over
        with self.lock:
            session=self.get(key,write=True); events=session.history()
            if len(events)!=expected_revision: raise Conflict('The review changed; check it again before creating a version')
            meta,_=self.source(key); current=meta['source_version']
            if type(version) is not int or not current<version<=99: raise ValueError(f'Choose a version between {current+1} and 99')
            month=session.manifest['start'][:7]
            if any((w['station'],w['month'],w['source_version'])==(meta['station'],month,version) for w in self.catalogue()):
                raise ValueError(f'Version {version} of {month} is already in the library: choose a higher number, or delete it first')
            if not isinstance(operator,str) or not operator.strip() or len(operator)>100: raise ValueError('Operator required')
            check,raw=final_check(session,events,lambda: self.source(key))
            if not check['archive_ready']: raise ValueError('Final check not passed: resolve the blockers and acknowledge the warnings first')
            raw=rewrite(raw,{},version=version)
            name=meta['filename'].lower().removesuffix('.gz')+'.gz'
            origin=dict(id=key,version=current,revision=len(events),dataset_id=session.manifest['dataset_id'])
            return self.import_archive(name,gzip.compress(raw,mtime=0),parent=origin,
                                       prepare=lambda child: carry_over(session,events,child,operator=operator.strip(),origin=origin))

    def adopt(self,path):
        """Copy a previous standalone workspace, including a consistent journal backup."""
        s=ReviewSession.open(path); self.guard(s.manifest['station'],True)
        key=hashlib.sha256(('legacy:'+s.manifest['dataset_id']).encode()).hexdigest()
        with self.lock:
            if (self.root/key).exists(): return key
            with staging(self.root,'.adopt-') as tmp:
                stage=tmp/'workspace'; stage.mkdir()
                for name in ('manifest.json','snapshot.npz','source.bin','source.json'):
                    # Content only: a read-only attribute would block later removal on Windows.
                    if (s.root/name).is_file(): shutil.copyfile(s.root/name,stage/name)
                with closing(sqlite3.connect(str(s.root/'review.sqlite'))) as src, closing(sqlite3.connect(str(stage/'review.sqlite'))) as dest: src.backup(dest)
                ReviewSession.open(stage); move_folder(stage,self.root/key)
        return key

    def delete(self,key,*,expected_revision,dataset_id):
        """Remove a review from the catalogue; retain the complete workspace for recovery."""
        from uuid import uuid4
        from bsrn.review.session import Conflict
        with self.lock:
            session=self.get(key,write=True)
            manifest=session.manifest
            if manifest['dataset_id'] != dataset_id or len(session.history()) != expected_revision:
                raise Conflict('Workspace changed; refresh the library before removing it')
            target=self.root/key
            trash=self.root/'.trash'
            if trash.is_symlink(): raise ValueError('Unsafe recovery directory')
            trash.mkdir(exist_ok=True,mode=0o700)
            tomb=trash/(key+'-'+uuid4().hex)
            move_folder(target,tomb)
            self._open.cache_clear()
            return dict(id=key,station=manifest['station'],dataset_id=dataset_id,deleted=True,recovery=tomb.name)

    def delete_station(self,station,*,expected):
        """Remove every review of a station, each one recoverable as after ``delete``.

        ``expected`` maps the workspace ids shown to the operator to their revisions:
        nothing is removed when the station has changed since."""
        from uuid import uuid4
        from bsrn.review.session import Conflict
        if not isinstance(station,str) or not re.fullmatch('[A-Z]{3}',station): raise ValueError('Invalid station code')
        self.guard(station,True)
        with self.lock:
            current={w['id']:w['revision'] for w in self.catalogue() if w['station']==station}
            if not current: raise ValueError(f'No file of station {station} in the library')
            if current!=expected: raise Conflict('The station changed; refresh the library before removing it')
            trash=self.root/'.trash'
            if trash.is_symlink(): raise ValueError('Unsafe recovery directory')
            trash.mkdir(exist_ok=True,mode=0o700)
            recovery=[]
            try:
                for key in current:
                    tomb=trash/(key+'-'+uuid4().hex)
                    move_folder(self.root/key,tomb)
                    recovery.append(tomb.name)
            except OSError as e:
                raise ValueError(f'{len(recovery)} of {len(current)} files removed, then a folder could not be moved. Close the programs using it and try again') from e
            finally: self._open.cache_clear()
            return dict(station=station,deleted=len(recovery),recovery=recovery)
