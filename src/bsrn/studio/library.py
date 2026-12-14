"""Persistent station/month/version catalogue. Workspaces remain independently portable."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import threading
from functools import lru_cache
from bsrn.review import ReviewSession
from . import archives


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
        m=json.loads((p/'manifest.json').read_text()); self.guard(m['station'],write)
        return self._open(key)

    def source(self,key):
        s=self.get(key); p=s.root/'source.json'
        if not p.is_file(): raise ValueError('No original archive attached to this workspace')
        meta=json.loads(p.read_text()); data=(s.root/'source.bin').read_bytes()
        if hashlib.sha256(data).hexdigest()!=meta['file_sha256']: raise ValueError('Original archive integrity check failed')
        raw=archives.unpack(meta['filename'],data)
        station,year,month,_=archives.identity(meta['filename'])
        if hashlib.sha256(raw).hexdigest()!=meta['content_sha256'] or station!=s.manifest['station'] or f'{year}-{month:02d}'!=s.manifest['start'][:7]:
            raise ValueError('Original archive content or identity integrity check failed')
        return meta,data

    def _catalogue_summary(self,p,m):
        # Cheap revision lookup lets large catalogues avoid reopening every snapshot.
        with sqlite3.connect(p/'review.sqlite') as db:
            revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM events').fetchone()[0]
        cache=p/'catalogue-summary.json'
        try:
            row=json.loads(cache.read_text())
            if row.get('quality_schema')==2 and row['revision']==revision and row['dataset_id']==m['dataset_id']:
                return row
        except (OSError,ValueError,KeyError,TypeError): pass
        s=self.get(p.name); events=s.history(); days=s.summary(events)
        row=dict(quality_schema=2,dataset_id=m['dataset_id'],revision=len(events),days=len(days),validated=sum(d['validated'] for d in days),pending=sum(d['pending'] for d in days))
        try:
            with tempfile.NamedTemporaryFile(mode='w',dir=p,delete=False,encoding='utf-8') as f:
                tmp=Path(f.name); json.dump(row,f)
            tmp.replace(cache)
        except OSError:
            if 'tmp' in locals(): tmp.unlink(missing_ok=True)
        return row

    def catalogue(self):
        rows=[]
        for p in self.paths():
            if p.is_symlink(): continue
            m=json.loads((p/'manifest.json').read_text())
            if not self.permitted(m['station']): continue
            summary=self._catalogue_summary(p,m)
            meta=json.loads((p/'source.json').read_text()) if (p/'source.json').exists() else {}
            rows.append(dict(id=p.name,dataset_id=m['dataset_id'],station=m['station'],station_name=meta.get('station_name',m['station']),month=m['start'][:7],filename=meta.get('filename','Legacy workspace'),source_version=meta.get('source_version'),revision=summary['revision'],days=summary['days'],validated=summary['validated'],pending=summary['pending'],archive=bool(meta),content_sha256=meta.get('content_sha256'),imported_at=m['created_at']))
        return sorted(rows,key=lambda x:(x['station'],x['month'],x['imported_at']),reverse=False)

    def import_archive(self,name,payload):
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
            with tempfile.TemporaryDirectory(prefix='.import-',dir=self.root) as tmp:
                stage=Path(tmp)/'workspace'
                from_dataset(ds,stage,clear_sky=self.clear_sky) if self.clear_sky else from_dataset(ds,stage)
                (stage/'source.bin').write_bytes(payload)
                (stage/'source.json').write_text(json.dumps(dict(info,filename=name,file_sha256=hashlib.sha256(payload).hexdigest(),content_sha256=hashlib.sha256(raw).hexdigest()),indent=2))
                try:
                    stage.rename(self.root/key)
                except OSError:
                    if not (self.root/key).exists(): raise
                    self.get(key,True); meta,_=self.source(key)
                    if meta['content_sha256']!=hashlib.sha256(raw).hexdigest(): raise ValueError('Existing workspace content hash mismatch')
                    return dict(id=key,status='existing',filename=name,content_sha256=meta['content_sha256'])
            return dict(id=key,status='imported',filename=name,validation=info,distinct_version=previous,content_sha256=hashlib.sha256(raw).hexdigest())

    def adopt(self,path):
        """Copy a previous standalone workspace, including a consistent journal backup."""
        s=ReviewSession.open(path); self.guard(s.manifest['station'],True)
        key=hashlib.sha256(('legacy:'+s.manifest['dataset_id']).encode()).hexdigest()
        with self.lock:
            if (self.root/key).exists(): return key
            with tempfile.TemporaryDirectory(prefix='.adopt-',dir=self.root) as tmp:
                stage=Path(tmp)/'workspace'; stage.mkdir()
                for name in ('manifest.json','snapshot.npz','source.bin','source.json'):
                    if (s.root/name).is_file(): shutil.copy2(s.root/name,stage/name)
                with sqlite3.connect(s.root/'review.sqlite') as src, sqlite3.connect(stage/'review.sqlite') as dest: src.backup(dest)
                ReviewSession.open(stage); stage.rename(self.root/key)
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
            target.rename(tomb)
            self._open.cache_clear()
            return dict(id=key,station=manifest['station'],dataset_id=dataset_id,deleted=True,recovery=tomb.name)
