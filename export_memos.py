"""Read-only extraction of Voice Memos from a completed Finder backup."""
import csv, hashlib, os, plistlib, re, unicodedata, json
from datetime import datetime
from pathlib import Path
ROOT = Path.home() / 'Library/Application Support/MobileSync/Backup'
FIELDS = ['title','recorded_at','duration_seconds','folder','favorite','recently_deleted','deleted_at','recording_id','unique_id','original_filename','exported_file','sha256','bytes','status']

def plist(path):
    with path.open('rb') as f: return plistlib.load(f)

def safe_title(title):
    s=unicodedata.normalize('NFC',str(title or 'Untitled recording'))
    s=re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', '_', s).strip(' .') or 'Untitled recording'
    while len(s.encode('utf-8'))>140: s=s[:-1]
    return s

def date_parts(value):
    try:
        d=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if d.tzinfo is None: return 'Unknown date',None
        return d.astimezone().strftime('%Y-%m-%d %H.%M.%S'), d.timestamp()
    except (ValueError, TypeError, OverflowError, OSError): return 'Unknown date',None

def file_hash(path):
    h=hashlib.sha256(); size=0
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            h.update(chunk); size+=len(chunk)
    return h.hexdigest(),size

def copy_verified(src,dest,timestamp):
    h=hashlib.sha256(); size=0
    with src.open('rb') as fin:
        out=dest.open('xb')
        try:
            with out:
                for chunk in iter(lambda:fin.read(1024*1024),b''):
                    out.write(chunk);h.update(chunk);size+=len(chunk)
                out.flush();os.fsync(out.fileno())
            if size==0 or file_hash(dest)!=(h.hexdigest(),size):raise IOError('Empty file or verification failed')
            if timestamp is not None:
                try:os.utime(dest,(timestamp,timestamp))
                except OSError:pass
        except BaseException:
            dest.unlink(missing_ok=True);raise
    return h.hexdigest(),size

def export(backup,extractor,out):
    loaded,early=extractor._load(backup)
    if early is not None:raise RuntimeError(early.get('error') or 'No memos: '+str(early.get('empty_reason','unknown')))
    source=loaded[0]
    memos,_=extractor._memos(backup,loaded)
    if not memos:raise RuntimeError('No recordings found.')
    out.mkdir(mode=0o700,parents=False,exist_ok=False)
    counts={}
    with (out/'Voice Memos.csv').open('x',encoding='utf-8-sig',newline='') as f, (out/'Voice Memos.jsonl').open('x',encoding='utf-8') as raw:
        writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();f.flush()
        for index,m in enumerate(memos,1):
            row=dict(title=m.get('title'),recorded_at=m.get('date'),duration_seconds=m.get('duration_seconds'),folder=m.get('folder'),favorite=m.get('is_favorite'),recently_deleted=m.get('is_deleted'),deleted_at=m.get('deleted_date'),recording_id=m.get('id'),unique_id=m.get('unique_id'),original_filename=m.get('file_name'))
            status='not_in_backup';src=None
            try:
                if not m.get('audio_available'):
                    status=m.get('audio_missing_reason') or 'not_in_backup'
                else:
                    name=m.get('file_name') or ''
                    if not name or Path(name).name!=name or '\\' in name:raise ValueError('Unsafe recording filename')
                    found=backup.get_file(source.relative(name),domain=source.domain)
                    if not found or not Path(found).is_file():status='missing_or_unreadable'
                    else:
                        src=Path(found);prefix,stamp=date_parts(m.get('date'))
                        ext=Path(name).suffix.lower()
                        if ext not in {'.m4a','.qta','.qt'}:ext='.m4a'
                        target=out/'Recently Deleted' if m.get('is_deleted') else out
                        target.mkdir(mode=0o700,exist_ok=True)
                        stem=f'{prefix} - {safe_title(m.get("title"))}'
                        n=1
                        while True:
                            dest=target/(stem+(f' ({n})' if n>1 else '')+ext)
                            try:digest,size=copy_verified(src,dest,stamp);break
                            except FileExistsError:n+=1
                        row.update(exported_file=str(dest.relative_to(out)),sha256=digest,bytes=size)
                        status='exported'
            except Exception as e:status='error: '+str(e)
            finally:
                if src is not None and backup.encrypted:
                    try:
                        if src.resolve().parent==Path(backup._temp_dir).resolve():
                            src.unlink(missing_ok=True)
                            for key,value in list(backup._file_cache.items()):
                                if value==str(src):backup._file_cache.pop(key,None)
                    except OSError:pass
            row['status']=status;counts[status]=counts.get(status,0)+1
            raw.write(json.dumps(row,ensure_ascii=False)+'\n');raw.flush()
            writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
            f.flush()
            print(f'[{index}/{len(memos)}] {status}: {m.get("title") or "Untitled"}',flush=True)
    return counts
