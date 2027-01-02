"""Actual isolated emulator output capture. Host waveform models are not runtime evidence."""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

RATE = 48000
PCM_BYTES = 2
SINK = 'ntf_qa_audio'
MONITOR = SINK + '.monitor'
QUIET_PEAK = 48
FRAME = RATE // 50


def samples(raw, offset):
    if len(raw) % PCM_BYTES or offset % PCM_BYTES or not 1.5*RATE*PCM_BYTES <= offset <= len(raw)-RATE*PCM_BYTES:
        raise RuntimeError('Invalid or insufficient real PCM capture window')
    result=array.array('h'); result.frombytes(raw)
    if sys.byteorder != 'little': result.byteswap()
    return result,offset//PCM_BYTES


def verify_silence(raw, offset):
    data,_=samples(raw,offset)
    if max(map(abs,data),default=0)>QUIET_PEAK:
        raise RuntimeError('Unexpected audible PCM in quiet control')


def extract_native_tone(raw, offset):
    data,mark=samples(raw,offset)
    if max(map(abs,data[:mark]),default=0)>QUIET_PEAK:
        raise RuntimeError('Capture was not quiet before real notification')
    after=data[mark:]
    if max(map(abs,after[-RATE:]),default=0)>QUIET_PEAK:
        raise RuntimeError('Capture did not settle to quiet after notification')
    active=[]
    for i in range(0,len(after)-FRAME+1,FRAME):
        block=after[i:i+FRAME]
        if sum(x*x for x in block)>=100**2*FRAME:active.append(i)
    if len(active)<4 or max(map(abs,after),default=0)<256:
        raise RuntimeError('No nontrivial real output burst')
    begin,end=active[0],active[-1]+FRAME
    if begin>12*RATE:
        raise RuntimeError('Audio burst too late relative to actual delivery trigger')
    if end-begin>8*RATE:
        raise RuntimeError('Audio burst too long/contaminated')
    return after[begin:end]


def decimate_tone(rawtone):
    # Keep whole burst, decimate with a fixed box anti-alias filter rather
    # than compare volume or mere presence. Correlate with bounded alignment.
    factor=12
    result=[sum(rawtone[i:i+factor])/factor for i in range(0,len(rawtone)-factor+1,factor)]
    mean=sum(result)/len(result)
    return tuple(x-mean for x in result)


def extract_tone(raw, offset):
    return decimate_tone(extract_native_tone(raw,offset))


def similarity(a,b):
    norm=math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
    if norm<=0:raise RuntimeError('Unusable PCM waveform')
    # Compare complete burst energy including any unmatched tail. ±40 ms
    # covers frame/onset jitter; unrelated partial matches cannot pass.
    radius=160
    best=0.0
    for shift in range(-radius,radius+1):
        aa,bb=(a[-shift:],b) if shift<0 else (a,b[shift:])
        best=max(best,abs(sum(x*y for x,y in zip(aa,bb)))/norm)
    return min(best,1.0)


def verify_waveforms(groups):
    if set(groups)!={'ordinary','a','b'} or any(len(v)!=2 for v in groups.values()):
        raise RuntimeError('Expected two captures each of ordinary and selected tones')
    within={k:similarity(*v) for k,v in groups.items()}
    between={}
    keys=sorted(groups)
    for i,k in enumerate(keys):
        for other in keys[i+1:]:
            between[f'{k}/{other}']=max(similarity(a,b) for a in groups[k] for b in groups[other])
    metrics={k:round(v,3) for k,v in {**within,**between}.items()}
    if min(within.values())<.85 or max(between.values())>.65:
        raise RuntimeError('Runtime waveforms ambiguous/nonrepeatable: '+str(metrics))
    return metrics


def pulse_list(kind):
    try:
        value=json.loads(subprocess.check_output(['pactl','-f','json','list',kind],stderr=subprocess.DEVNULL,timeout=5))
    except (OSError,ValueError,subprocess.SubprocessError):
        raise RuntimeError('Dedicated PulseAudio state unavailable') from None
    if not isinstance(value,list):raise RuntimeError('Unexpected PulseAudio state')
    return value


def emulator_process(pid, root_pid):
    """Only the launched emulator or its qemu child, not a host audio player."""
    try:
        pid=int(pid)
        executable=Path(os.readlink(f'/proc/{pid}/exe')).resolve()
        emulator_dir=(Path(os.environ['ANDROID_HOME'])/'emulator').resolve()
        if not executable.is_relative_to(emulator_dir) or not executable.name.startswith(('qemu-system-x86_64','emulator')):
            return False
        for _ in range(8):
            if pid==root_pid:return True
            if pid<2:return False
            status=Path(f'/proc/{pid}/status').read_text().splitlines()
            parents=[line for line in status if line.startswith('PPid:')]
            if len(parents)!=1:return False
            pid=int(parents[0].split()[1])
    except (OSError,ValueError,TypeError,KeyError):return False
    return False


def topology(sinks,sources):
    # pactl v16.1/v17.0 serialize both directions as `monitor_source`
    # (pa_sink_info.monitor_source_name / pa_source_info.monitor_of_sink_name).
    if len(sinks)!=1 or len(sources)!=1:
        raise RuntimeError('PulseAudio server is not isolated to one sink and monitor')
    sink,source=sinks[0],sources[0]
    if (sink.get('name')!=SINK or source.get('name')!=MONITOR
            or sink.get('monitor_source')!=MONITOR or source.get('monitor_source')!=SINK
            or sink.get('mute') is not False or source.get('mute') is not False
            or any(not isinstance(row.get('index'),int) or
                   not str(row.get('sample_specification','')).endswith('2ch 48000Hz')
                   for row in (sink,source))):
        raise RuntimeError('Exact unmuted output sink/monitor topology not observed')
    return sink['index'],source['index']


class PulseOutput:
    def __init__(self):
        root=Path(os.environ['QA_AUDIO_ROOT']).resolve(strict=True)
        if (os.environ.get('PULSE_SERVER') != f'unix:{root}/native'
                or os.environ.get('PULSE_SINK')!=SINK or os.environ.get('QEMU_AUDIO_DRV')!='pa'
                or not (root/'native').is_socket() or root.stat().st_mode & 0o077):
            raise RuntimeError('Dedicated audio path not established')
        self.root=root
        self.emulator_pid=int(os.environ['QA_AUDIO_EMULATOR_PID'])
        self.sink,self.source=topology(pulse_list('sinks'),pulse_list('sources'))
        print('[AUDIO] dedicated single output sink/monitor confirmed',flush=True)

    def recorder(self,pid):
        if topology(pulse_list('sinks'),pulse_list('sources'))!=(self.sink,self.source):
            raise RuntimeError('Dedicated audio topology changed')
        outputs=pulse_list('source-outputs')
        exact=[row for row in outputs if row.get('source')==self.source and
               str(row.get('properties',{}).get('application.process.id'))==str(pid)]
        if len(exact)!=1:raise RuntimeError('Exact recorder/monitor connection not observed')

    def playback(self):
        inputs=pulse_list('sink-inputs')
        if any(row.get('sink')!=self.sink or row.get('mute') is not False or
               not emulator_process(row.get('properties',{}).get('application.process.id'),self.emulator_pid)
               for row in inputs):
            raise RuntimeError('Non-emulator or wrong/muted sink input observed')
        return bool(inputs)

    def capture(self, action, label, *, silent=False, native_observer=None):
        """Capture the real host monitor before/during/after an actual bridge action."""
        stop=threading.Event(); triggered=threading.Event(); heard=threading.Event(); errors=[]
        def observe():
            try:
                while not stop.is_set():
                    if self.playback() and triggered.is_set():heard.set()
                    stop.wait(.15)
            except Exception as error:
                errors.append(error);stop.set()
        with tempfile.TemporaryDirectory(prefix='pcm-',dir=self.root) as directory:
            file=Path(directory)/'capture.s16le'
            with file.open('wb') as stream:
                proc=subprocess.Popen(['parec','--raw',f'--device={MONITOR}', '--format=s16le',
                    f'--rate={RATE}','--channels=1','--latency-msec=100'],stdout=stream,stderr=subprocess.DEVNULL)
                observer=threading.Thread(target=observe,daemon=True);observer.start()
                try:
                    deadline=time.monotonic()+8
                    while file.stat().st_size<2*RATE*PCM_BYTES:
                        if proc.poll() is not None or errors or time.monotonic()>deadline:
                            raise RuntimeError('Monitor PCM stream did not start')
                        time.sleep(.1)
                    self.recorder(proc.pid)
                    offset=file.stat().st_size
                    triggered.set()
                    action()
                    time.sleep(6)
                    if proc.poll() is not None or errors:raise RuntimeError('Actual audio monitor/stream identity interrupted')
                    self.recorder(proc.pid)
                finally:
                    stop.set();observer.join(timeout=6)
                    if proc.poll() is None:proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
                if observer.is_alive() or errors:raise RuntimeError('Audio output identity observation failed')
            raw=file.read_bytes()
            pcm,mark=samples(raw,offset)
            print(f'[AUDIO] {label} capture: bytes={len(raw)} sha256={hashlib.sha256(raw).hexdigest()} '+
                  f'prefix_peak={max(map(abs,pcm[:mark]),default=0)} '+
                  f'after_peak={max(map(abs,pcm[mark:]),default=0)} '+
                  f'tail_peak={max(map(abs,pcm[-RATE:]),default=0)} emulator_stream={heard.is_set()}',flush=True)
            if silent:
                verify_silence(raw,offset);tone=None
            else:
                if not heard.is_set():raise RuntimeError('No observed emulator output stream during real delivery')
                native=extract_native_tone(raw,offset)
                tone=decimate_tone(native)
                if native_observer is not None:
                    native_observer(native)
            print(f'[AUDIO] {label}: '+('quiet' if silent else f'burst_samples_4k={len(tone)}'),flush=True)
            return tone
