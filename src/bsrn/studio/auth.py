"""Optional authenticated profiles for a shared local service; no public binding."""
import base64
import binascii
import hashlib
import hmac
import json
import secrets
from pathlib import Path
from .library import Library

ITERATIONS=600_000


def password_hash(password, salt=None):
    salt=secrets.token_hex(16) if salt is None else salt
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),ITERATIONS).hex()
    return f'pbkdf2-sha256${salt}${digest}'


def verify(password, encoded):
    try:
        method,salt,digest=encoded.split('$')
        if method!='pbkdf2-sha256' or len(salt)!=32 or len(digest)!=64: return False
        return hmac.compare_digest(password_hash(password,salt),encoded)
    except (ValueError,TypeError): return False


class Profiles:
    def __init__(self, library, config):
        entries=json.loads(Path(config).read_text())
        if not isinstance(entries,dict) or not entries: raise ValueError('Nonempty JSON user mapping required')
        self.entries={}
        self.dummy=password_hash(secrets.token_hex(24))
        for username,entry in entries.items():
            if not username or ':' in username or not isinstance(entry,dict): raise ValueError('Invalid user profile')
            role=entry.get('role'); station=entry.get('station')
            if role not in ('operator','executive'): raise ValueError('Authenticated roles: operator or executive')
            encoded=entry['password_hash']
            if not isinstance(encoded,str) or not encoded.startswith('pbkdf2-sha256$'): raise ValueError('Use a PBKDF2 password hash')
            lib=Library(library.root,role=role,station=station,operator=username,clear_sky=library.clear_sky); lib.lock=library.lock
            self.entries[username]=(encoded,lib)

    def authenticate(self, header):
        try:
            scheme,encoded=header.split(' ',1)
            if scheme.lower()!='basic' or len(encoded)>4096: return None
            username,password=base64.b64decode(encoded,validate=True).decode('utf-8').split(':',1)
        except (ValueError,UnicodeError,binascii.Error): return None
        item=self.entries.get(username)
        valid=verify(password,item[0] if item else self.dummy)
        return item[1] if valid and item else None


if __name__=='__main__':
    import getpass
    password=getpass.getpass('Password: ')
    if len(password)<12: raise SystemExit('Use at least 12 characters')
    if password!=getpass.getpass('Repeat: '): raise SystemExit('Passwords differ')
    print(password_hash(password))
