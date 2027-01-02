"""Verify actual private PipeWire server identity without dumping host state."""
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

from emulator_audio import pulse_list, topology


def owns_listener(path, pid):
    try:
        meta=path.lstat()
        if not stat.S_ISSOCK(meta.st_mode) or meta.st_uid!=os.getuid():
            return False
        # A filesystem socket inode is not the kernel socket inode.
        # Require the exact listening UNIX path and the daemon's open fd.
        rows=[line.split(maxsplit=7) for line in Path('/proc/net/unix').read_text().splitlines()[1:]]
        matches=[row[6] for row in rows if len(row)==8 and row[7]==str(path)
                 and row[3]=='00010000' and row[4]=='0001' and row[5]=='01']
        if len(matches)!=1:return False
        for fd in Path(f'/proc/{pid}/fd').iterdir():
            try:
                if os.readlink(fd)==f'socket:[{matches[0]}]':return True
            except FileNotFoundError:pass
    except (OSError,ValueError):pass
    return False


def pipewire_server(info,address):
    server=re.findall(r'^Server String: ([^\n]+)$',info,re.M)
    name=re.findall(r'^Server Name: ([^\n]+)$',info,re.M)
    return server==[address] and len(name)==1 and bool(
        re.fullmatch(r'PulseAudio \(on PipeWire [0-9]+(?:\.[0-9]+)+\)',name[0]))


def verify(root,core,pulse,wireplumber, *, require_topology):
    meta=root.lstat()
    if (root.resolve()!=root or not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=os.getuid()
            or stat.S_IMODE(meta.st_mode)!=0o700
            or any(os.environ.get(key)!=str(root) for key in
                   ('XDG_RUNTIME_DIR','PIPEWIRE_RUNTIME_DIR','PULSE_RUNTIME_PATH'))
            or os.environ.get('PIPEWIRE_REMOTE')!='pipewire-0'
            or os.environ.get('PULSE_SERVER')!=f'unix:{root}/native'):
        raise RuntimeError('Private audio root or client addresses disagree')
    for pid,cmd in ((core,'pipewire'),(pulse,'pipewire-pulse'),(wireplumber,'wireplumber')):
        binary=shutil.which(cmd)
        if not binary or Path(f'/proc/{pid}/exe').resolve(strict=True)!=Path(binary).resolve(strict=True):
            raise RuntimeError('Actual private audio daemon executable identity unavailable')
    if not owns_listener(root/'pipewire-0',core) or not owns_listener(root/'native',pulse):
        raise RuntimeError('Exact private core and Pulse listener PID ownership not established')
    info=subprocess.check_output(['pactl','info'],text=True,stderr=subprocess.DEVNULL,timeout=5)
    if not pipewire_server(info,f'unix:{root}/native'):
        raise RuntimeError('Actual private Pulse-compatible server is not PipeWire')
    if require_topology:
        topology(pulse_list('sinks'),pulse_list('sources'))


if __name__=='__main__':
    try:
        if len(sys.argv)!=6 or sys.argv[5] not in ('server','topology'):raise RuntimeError('Exact probe identity arguments required')
        verify(Path(sys.argv[1]),*(int(p) for p in sys.argv[2:5]),require_topology=sys.argv[5]=='topology')
    except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as exc:
        print('[PIPEWIRE] identity gate failed:',str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__,flush=True)
        raise SystemExit(1)
    print('[PIPEWIRE] actual private core and Pulse-compatible listeners, daemon PIDs and server identity verified; topology='+sys.argv[5],flush=True)
