"""Partial prepublication gate: actual APK known canaries and ZIP integrity.

NOT a complete sensitive-content or approved-origin audit. A caller must still
review actual manifest/resources/DEX/assets and all unexplained data/origins.
No matched bytes, entry names, secrets or paths are returned or logged.
"""
import base64
import hashlib
import itertools
import os
from pathlib import Path
import stat
import struct
import zipfile
import zlib


MAX_RAW=512*1024*1024
MAX_DECOMPRESSED=1024*1024*1024
MAX_ENTRIES=20000
MAX_CENTRAL=32*1024*1024
FIXTURE_TEXT=(
    'synthetic-api-', 'qa-login-only', 'qa-first@example.invalid',
    'qa-second@example.invalid', 'qa-other@example.invalid',
    'qa-bot@example.invalid', 'qa-replacement@example.invalid',
    'qa-duplicate@example.invalid', 'QA personal fixture ',
    'qa-channel','qa-topic','qa-projects','qa-unconfigured','qa-zz-','qa-sounds','QA channel','wrong.invalid',
    '127.0.0.1:18765','127.0.0.1:18766','127.0.0.1:18768',
)
PRIVATE_KEY_TEXT=(
    '-----BEGIN PRIVATE KEY-----','-----BEGIN ENCRYPTED PRIVATE KEY-----',
    '-----BEGIN RSA PRIVATE KEY-----','-----BEGIN EC PRIVATE KEY-----',
    '-----BEGIN DSA PRIVATE KEY-----','-----BEGIN OPENSSH PRIVATE KEY-----',
)
FORBIDDEN_NAMES={
    'release-keystore.properties','keystore.pass','managed-fixture.json',
    'managed-personal-fixture.json','server.key','ca.key',
}
FORBIDDEN_SUFFIXES=('.p12','.pfx','.jks','.keystore','.key')


class ArchiveAuditBlocked(RuntimeError):
    """Fixed messages only, never raw archive content or private input."""


def needles_for(key,password,build_roots):
    # Bound even arbitrary iterators, and retain every validated root.
    try:build_roots=tuple(itertools.islice(iter(build_roots),17))
    except TypeError:raise ArchiveAuditBlocked('Known canary inputs unavailable or invalid') from None
    if (not isinstance(key,bytes) or not key or len(key)>128*1024
            or not isinstance(password,str) or not password or len(password)>1024
            or not 1<=len(build_roots)<=16 or any(not isinstance(p,str) or not p.startswith('/') or p=='/' or len(p)>4096 for p in build_roots)):
        raise ArchiveAuditBlocked('Known canary inputs unavailable or invalid')
    try:
        texts=(*FIXTURE_TEXT,*PRIVATE_KEY_TEXT,*build_roots,password,
               base64.b64encode(key).decode('ascii'),
               base64.b64encode(password.encode('utf-8')).decode('ascii'))
        return tuple({key,*(text.encode(encoding) for text in texts for encoding in
                             ('utf-8','utf-16le','utf-16be','utf-32le','utf-32be'))})
    except UnicodeError:raise ArchiveAuditBlocked('Known canary input encoding invalid') from None


def reject_matches(data,needles):
    if any(needle in data for needle in needles):
        raise ArchiveAuditBlocked('Known sensitive content canary detected')


def scan_chunks(chunks,needles,expected,*,digest=None,expected_crc=None):
    if not 0<=expected<=MAX_DECOMPRESSED:
        raise ArchiveAuditBlocked('Archive size or scan limits exceeded')
    overlap=max(map(len,needles))-1
    tail=b'';count=0;crc=0
    for chunk in chunks:
        count+=len(chunk)
        if count>expected:raise ArchiveAuditBlocked('Archive bytes exceed declared size')
        if digest is not None:digest.update(chunk)
        if expected_crc is not None:crc=zlib.crc32(chunk,crc)
        window=tail+chunk
        reject_matches(window,needles)
        tail=window[-overlap:] if overlap else b''
    if count!=expected or (expected_crc is not None and crc!=expected_crc):
        raise ArchiveAuditBlocked('Archive size or CRC differs from actual bytes')
    return count


def scan_stream(stream,needles,expected,chunk_size,*,digest=None):
    if not 1<=chunk_size<=4*1024*1024:raise ArchiveAuditBlocked('Invalid scan block size')
    return scan_chunks(iter(lambda:stream.read(chunk_size),b''),needles,expected,digest=digest)


def read_exact(raw,size):
    data=raw.read(size)
    if len(data)!=size:raise ArchiveAuditBlocked('Truncated ZIP structure or payload')
    return data


def central_bounds(raw,size):
    # APKs here are bounded non-ZIP64 single-disk archives. Prevalidate EOCD
    # before ZipFile allocates or iterates an attacker-controlled central dir.
    length=min(size,65535+22)
    raw.seek(size-length);tail=read_exact(raw,length)
    candidates=[];position=0
    while (position:=tail.find(b'PK\x05\x06',position))>=0:
        if len(tail)-position>=22:
            values=struct.unpack_from('<4s4H2IH',tail,position)
            if position+22+values[-1]==len(tail):candidates.append((size-length+position,values))
        position+=4
    if len(candidates)!=1:raise ArchiveAuditBlocked('Ambiguous or missing ZIP end directory')
    end,(_,disk,cd_disk,on_disk,count,cd_size,cd_offset,_)=candidates[0]
    if (end!=size-length+tail.rfind(b'PK\x05\x06') or disk or cd_disk or on_disk!=count
            or not 1<=count<=MAX_ENTRIES or not 46*count<=cd_size<=MAX_CENTRAL or cd_offset+cd_size!=end):
        raise ArchiveAuditBlocked('Unsupported or oversized ZIP central directory')
    # CPython can override EOCD with a preceding ZIP64 locator, or allocate by
    # central byte length despite a forged small EOCD count. Prewalk exact
    # record headers and lengths before constructing ZipFile.
    if end>=20:
        raw.seek(end-20)
        if read_exact(raw,4)==b'PK\x06\x07':raise ArchiveAuditBlocked('ZIP64 locator not allowed')
    raw.seek(cd_offset)
    for _ in range(count):
        if raw.tell()+46>end:raise ArchiveAuditBlocked('Truncated central ZIP record')
        header=read_exact(raw,46)
        if header[:4]!=b'PK\x01\x02':raise ArchiveAuditBlocked('Unexpected central ZIP record')
        n,e,c=struct.unpack_from('<HHH',header,28)
        if n<1 or raw.tell()+n+e+c>end:raise ArchiveAuditBlocked('Central ZIP record exceeds bounds')
        raw.seek(n+e+c,os.SEEK_CUR)
    if raw.tell()!=end:raise ArchiveAuditBlocked('Central ZIP record count differs from EOCD')
    return cd_offset,count


def local_payload(raw,entry,limit):
    raw.seek(entry.header_offset)
    signature,_,flags,method,_,_,crc,compressed,plain,nlen,elen=struct.unpack('<4s5H3I2H',read_exact(raw,30))
    if (signature!=b'PK\x03\x04' or flags!=entry.flag_bits or method!=entry.compress_type
            or flags&~0x080e or nlen<1):
        raise ArchiveAuditBlocked('Local ZIP header disagrees with central directory')
    name=read_exact(raw,nlen).decode('utf-8' if flags&0x800 else 'cp437')
    read_exact(raw,elen)
    if name!=entry.orig_filename:raise ArchiveAuditBlocked('Local ZIP entry name disagrees with central directory')
    expected=(entry.CRC,entry.compress_size,entry.file_size)
    if flags&8:
        if any(value not in (0,target) for value,target in zip((crc,compressed,plain),expected)):
            raise ArchiveAuditBlocked('Local ZIP descriptor metadata disagrees')
    elif (crc,compressed,plain)!=expected:
        raise ArchiveAuditBlocked('Local ZIP size or CRC metadata disagrees')
    start=raw.tell();end=start+entry.compress_size
    if end>limit:raise ArchiveAuditBlocked('Overlapping or out-of-bounds ZIP payload')
    if flags&8:
        raw.seek(end)
        data=read_exact(raw,min(16,limit-end))
        lengths=[]
        if len(data)>=12 and struct.unpack_from('<III',data)==expected:lengths.append(12)
        if len(data)>=16 and data[:4]==b'PK\x07\x08' and struct.unpack_from('<III',data,4)==expected:lengths.append(16)
        if len(lengths)!=1:raise ArchiveAuditBlocked('ZIP data descriptor missing or ambiguous')
        end+=lengths[0]
    return start,end


def verify_gap(raw,end,limit,last):
    if end==limit:return
    # zipalign padding belongs in local extra fields. Only allow the usual
    # APK signing-block envelope after the final entry; raw canaries already
    # scanned it, and actual cryptographic signer verification is independent.
    if not last or limit-end<32:
        raise ArchiveAuditBlocked('Unaccounted bytes between ZIP entries')
    raw.seek(limit-24);size,magic=struct.unpack('<Q16s',read_exact(raw,24))
    raw.seek(end);first=struct.unpack('<Q',read_exact(raw,8))[0]
    if magic!=b'APK Sig Block 42' or size!=first or size+8!=limit-end:
        raise ArchiveAuditBlocked('Unaccounted APK bytes before central directory')


def compressed_chunks(raw,size,chunk_size):
    remaining=size
    while remaining:
        data=read_exact(raw,min(remaining,chunk_size));remaining-=len(data)
        yield data


def entry_chunks(raw,entry,chunk_size):
    if entry.compress_type==zipfile.ZIP_STORED:
        if entry.compress_size!=entry.file_size:raise ArchiveAuditBlocked('Stored ZIP entry size inconsistent')
        yield from compressed_chunks(raw,entry.compress_size,chunk_size)
        return
    inflater=zlib.decompressobj(-15)
    for data in compressed_chunks(raw,entry.compress_size,chunk_size):
        while data:
            output=inflater.decompress(data,chunk_size)
            if inflater.unused_data:raise ArchiveAuditBlocked('Extra data after DEFLATE stream')
            pending=inflater.unconsumed_tail
            if len(pending)==len(data) and not output:raise ArchiveAuditBlocked('Non-progressing DEFLATE stream')
            if output:yield output
            data=pending
    # ZipFile.read can silently truncate to the declared uncompressed size.
    # Require the entire compressed stream to terminate and scan all output,
    # including any output produced beyond a forged declared prefix.
    while not inflater.eof:
        output=inflater.decompress(b'',chunk_size)
        if not output:break
        yield output
    if not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
        raise ArchiveAuditBlocked('Incomplete or ambiguous DEFLATE stream')


def entry_name(info):
    name=info.filename
    pieces=name.removesuffix('/').split('/')
    mode=stat.S_IFMT(info.external_attr>>16)
    if (not name or name!=info.orig_filename or name.startswith('/') or '\\' in name
            or any(p in ('','.','..') or ':' in p or any(ord(c)<32 or ord(c)==127 for c in p) for p in pieces)
            or info.flag_bits&1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
            or mode not in (0,stat.S_IFREG,stat.S_IFDIR)
            or (mode==stat.S_IFDIR and not info.is_dir())
            or (mode==stat.S_IFREG and info.is_dir())
            or (info.is_dir() and info.file_size!=0)):
        raise ArchiveAuditBlocked('Unsafe or unsupported archive entry')
    if pieces[-1].casefold() in FORBIDDEN_NAMES or pieces[-1].casefold().endswith(FORBIDDEN_SUFFIXES):
        raise ArchiveAuditBlocked('Forbidden sensitive archive entry type')
    return name


def audit_known_canaries(apk,key,password,build_roots,*,chunk_size=1024*1024):
    needles=needles_for(key,password,build_roots)
    try:
        path=Path(apk)
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as raw:
            info=os.fstat(raw.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=MAX_RAW:
                raise ArchiveAuditBlocked('Expected bounded regular APK')
            digest=hashlib.sha256()
            scan_stream(raw,needles,info.st_size,chunk_size,digest=digest)
            offset,count=central_bounds(raw,info.st_size)
            raw.seek(0)
            with zipfile.ZipFile(raw) as archive:
                files=sorted(archive.infolist(),key=lambda entry:entry.header_offset)
                if (len(files)!=count or archive.start_dir!=offset or files[0].header_offset!=0
                        or sum(entry.file_size for entry in files)>MAX_DECOMPRESSED):
                    raise ArchiveAuditBlocked('Archive entry count, offsets or total size inconsistent')
                seen=set();names=set();content_bytes=0
                reject_matches(archive.comment,needles)
                for index,entry in enumerate(files):
                    name=entry_name(entry)
                    if name.casefold() in seen:raise ArchiveAuditBlocked('Duplicate archive entry')
                    seen.add(name.casefold())
                    reject_matches(name.encode('utf-8'),needles)
                    reject_matches(entry.extra,needles);reject_matches(entry.comment,needles)
                    last=index+1==len(files)
                    limit=offset if last else files[index+1].header_offset
                    start,end=local_payload(raw,entry,limit)
                    verify_gap(raw,end,limit,last)
                    raw.seek(start)
                    content_bytes+=scan_chunks(entry_chunks(raw,entry,chunk_size),needles,
                                               entry.file_size,expected_crc=entry.CRC)
                    if not entry.is_dir():names.add(name)
                if (not {'AndroidManifest.xml','resources.arsc','classes.dex'}<=names
                        or not any(name.startswith('assets/flutter_assets/') for name in names)):
                    raise ArchiveAuditBlocked('Required Android and Flutter archive sections missing')
            raw.seek(0)
            rehash=hashlib.sha256()
            scan_stream(raw,needles,info.st_size,chunk_size,digest=rehash)
            final=path.lstat()
            if (not stat.S_ISREG(final.st_mode) or (final.st_dev,final.st_ino)!=(info.st_dev,info.st_ino)
                    or rehash.hexdigest()!=digest.hexdigest()):
                raise ArchiveAuditBlocked('APK identity or digest changed during known-canary scan')
        return {'scope':'known-canaries-only','entries':len(files),'decompressed_bytes':content_bytes,
                'raw_bytes':info.st_size,'sha256':digest.hexdigest()}
    except ArchiveAuditBlocked:raise
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,NotImplementedError,UnicodeError,zlib.error,EOFError,struct.error):
        raise ArchiveAuditBlocked('Unreadable or malformed actual APK archive') from None
