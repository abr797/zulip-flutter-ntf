"""Disposable API33 built-in Settings output diagnostic. No app or APK under test."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from emulator_audio import PulseOutput, emulator_process, pulse_list
from native_tone_picker import observe, SYSTEM_COMPONENT

SETTINGS = 'com.android.settings'
TITLE = 'Default notification sound'
ALLOWED_PLAYER = {'com.android.soundpicker', 'com.android.systemui', SETTINGS,
                  'com.android.providers.media', 'com.android.providers.media.module'}


def note(label, value):
    print(f'[BACKEND] {label}: {value}', flush=True)


def single(pattern, text):
    found = re.findall(pattern, text, re.M)
    return found[0] if len(found) == 1 else None


def guest_policy(report):
    heading=r'^- STREAM_NOTIFICATION(?: \(aliased to: STREAM_RING\))?:[ \t]*$'
    block = single(heading+r'\n((?:[ \t]+[^\n]*\n)+)', report) or ''
    structural=[line.strip() for line in report.splitlines() if re.fullmatch(r'[ \t]*- STREAM_NOTIFICATION(?: \(aliased to: STREAM_[A-Z_]+\))?:[ \t]*',line)]
    # Later Android 13 QPR AudioService explicitly spells the ring alias.
    # Report only fixed stream header grammar; no raw dumps or arbitrary labels.
    if not block:note('guest notification stream headers',structural[:4])
    # Only the actual API33 stream section; historical ringer lines are not used.
    route = single(r'^\s*Devices: ([a-zA-Z0-9_, ()-]+)$', block)
    fields = dict(alias='ring' if '- STREAM_NOTIFICATION (aliased to: STREAM_RING):' in structural else 'direct' if '- STREAM_NOTIFICATION:' in structural else 'unknown',
                  internal=single(r'^- mode \(internal\) = (NORMAL|VIBRATE|SILENT)\s*$', report),
                  external=single(r'^- mode \(external\) = (NORMAL|VIBRATE|SILENT)\s*$', report),
                  zen=single(r'^- zen mode:(ZEN_MODE_[A-Z_]+)\s*$', report),
                  muted=single(r'^\s*Muted: (true|false)\s*$', block),
                  muted_internal=single(r'^\s*Muted Internally: (true|false)\s*$', block),
                  volume=single(r'^\s*streamVolume:\s*([0-9]+)\s*$', block), route=route)
    fields['ready'] = (fields['internal']==fields['external']=='NORMAL' and fields['zen']=='ZEN_MODE_OFF'
                       and fields['muted']==fields['muted_internal']=='false'
                       and fields['volume'] is not None and int(fields['volume'])>0
                       and fields['alias'] in ('direct','ring') and len(structural)==1 and route=='speaker(2)')
    return fields


def active_players(report):
    return {tuple(map(int, row[:4]))+(row[4],) for row in re.findall(
        r'^\s*AudioPlaybackConfiguration piid:(\d+) deviceId:(\d+) type:[^\n]+? '
        r'u/pid:(\d+)/(\d+) state:started attr:AudioAttributes: usage='
        r'(USAGE_NOTIFICATION(?:_RINGTONE)?)\b[^\n]*$', report, re.M)}


def launch_evidence(argv, env, root):
    expected = {'QEMU_AUDIO_DRV':'pa','PULSE_SERVER':f'unix:{root}/native',
                'PULSE_SINK':'ntf_qa_audio','PULSE_COOKIE':f'{root}/cookie','PULSE_RUNTIME_PATH':root,
                'QEMU_PA_SERVER':f'unix:{root}/native','QEMU_PA_SINK':'ntf_qa_audio'}
    matches = {key:env.get(key)==value for key,value in expected.items()}
    flags = []
    disabled = False
    for i, arg in enumerate(argv):
        if arg in ('-no-audio','-noaudio'):
            flags.append(arg); disabled=True
        option,sep,inline=arg.partition('=')
        if option in ('-audio','-audiodev','-soundhw'):
            value=inline if sep else argv[i+1] if i+1<len(argv) else ''
            parts=value.split(',')
            if option=='-soundhw':
                flags.append((option,'none' if value=='none' else 'device-model'))
                disabled |= value=='none' or not value
                continue
            drivers=[x.removeprefix('driver=') for x in parts if x.startswith('driver=')]
            if parts and '=' not in parts[0]:drivers.insert(0,parts[0])
            driver=drivers[0] if len(drivers)==1 else 'unknown'
            flags.append((option,driver if driver in ('none','pa','alsa','sdl','oss','wav','coreaudio','dsound') else 'other'))
            disabled |= driver!='pa'
    out = env.get('QEMU_AUDIO_OUT_DRV')
    return {'ready':all(matches.values()) and not disabled and out in (None,'pa'),
            'env_matches':matches, 'audio_flags':flags,
            'out_driver':out if out in ('pa','alsa','sdl','oss','none','null') else 'unset' if out is None else 'other'}


def inspect_launch(output):
    pids = sorted(int(p.name) for p in Path('/proc').iterdir() if p.name.isdigit()
                  and emulator_process(p.name,output.emulator_pid))
    if output.emulator_pid not in pids:
        raise RuntimeError('Actual emulator launch process not retained')
    checked = []
    for pid in pids:
        try:
            argv=Path(f'/proc/{pid}/cmdline').read_bytes().decode().strip('\0').split('\0')
            values=Path(f'/proc/{pid}/environ').read_bytes().decode().strip('\0').split('\0')
            env=dict(x.split('=',1) for x in values if '=' in x)
            result=launch_evidence(argv,env,str(output.root))
            exe=Path(os.readlink(f'/proc/{pid}/exe')).name
        except (OSError,UnicodeError,ValueError):
            raise RuntimeError('Effective emulator argv/environment unavailable') from None
        note('actual launch',{'pid':pid,'executable':exe,**result})
        try:
            maps=Path(f'/proc/{pid}/maps').read_text()
            files=set(re.findall(r'(/[^\n ]*/libpulse[^\n / ]*)$',maps,re.M))
            audio_libraries=[]
            sdk=Path(os.environ['ANDROID_HOME']).resolve()
            for path in sorted(files):
                file=Path(path).resolve()
                audio_libraries.append((file.name,'SDK' if file.is_relative_to(sdk) else 'system' if file.is_relative_to('/usr/lib') or file.is_relative_to('/lib') else 'other'))
            note('actual mapped PA libraries',audio_libraries)
        except (OSError,ValueError,KeyError):note('actual mapped PA libraries','unavailable')
        checked.append(result['ready'])
    if not all(checked):
        raise RuntimeError('Actual process audio launch configuration disagrees with intended isolated path')


def bounds(node):
    match=re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]',node.get('bounds',''))
    if not match:return None
    a,b,c,d=map(int,match.groups())
    return (a,b,c,d) if a<c and b<d else None


def normalized_focus(report):
    values=re.findall(r'^\s*mCurrentFocus=(.+)$',report,re.M)
    matches=[re.fullmatch(r'Window\{\S+ u0 ([\w.]+/[\w.$]+)\}',value.strip()) for value in values]
    if not matches or not all(matches):return None
    components=set()
    for match in matches:
        package,cls=match[1].split('/',1)
        components.add(package+'/'+(package+cls if cls.startswith('.') else cls))
    return next(iter(components)) if len(components)==1 else None


def exact_settings_row(nodes, geometry=bounds):
    targets=[n for n in nodes if n.get('package')==SETTINGS and n.get('text')==TITLE
             and n.get('enabled')=='true' and geometry(n)]
    if len(targets)!=1:return None
    parents={c:p for p in nodes for c in p}
    row=targets[0]
    while row is not None and row.get('clickable')!='true':row=parents.get(row)
    if (row is None or row.get('package')!=SETTINGS or row.get('enabled')!='true'
            or row.get('scrollable')=='true' or not geometry(row)):
        return None
    a,b,c,d=geometry(row); x,y,z,w=geometry(targets[0])
    return row if a<=x<z<=c and b<=y<w<=d else None


class SettingsDevice:
    def __init__(self,serial):
        self.serial=serial;self.count=0
        sizes=re.findall(r'^\s*(?:Physical|Override) size:\s*(\d+)x(\d+)\s*$',self.shell('wm','size'),re.M)
        if not sizes:raise RuntimeError('Actual Android display size not observed')
        self.width,self.height=map(int,sizes[-1])
    def adb(self,*args, timeout=10):
        return subprocess.check_output(['adb','-s',self.serial,*args],text=True,timeout=timeout,
                                       stderr=subprocess.DEVNULL).replace('\r','')
    def shell(self,*args,timeout=10):return self.adb('shell',*args,timeout=timeout)
    def nodes(self):
        remote='/data/local/tmp/ntf-audio-settings-ui.xml'
        self.shell('uiautomator','dump',remote,timeout=15)
        try:
            tree=ET.fromstring(self.adb('exec-out','cat',remote))
            nodes=list(tree.iter('node'))
            self.count=len(nodes)
            return nodes
        finally:self.shell('rm','-f',remote)
    def ui_dump_status(self):return f'{self.count} nodes'
    def focused_component(self):
        return normalized_focus(self.shell('dumpsys','window'))
    def bounds(self,node):
        box=bounds(node)
        return box if box and box[2]<=self.width and box[3]<=self.height else None
    @staticmethod
    def label(node):return '\n'.join(x for x in (node.get('text'),node.get('content-desc')) if x)
    def tap(self,node):
        box=self.bounds(node)
        if box is None:raise RuntimeError('Native click target out of actual display')
        a,b,c,d=box
        self.shell('input','tap',str((a+c)//2),str((b+d)//2))
    def audio(self):return self.shell('dumpsys','audio')
    def process_names(self):
        table=self.shell('ps','-A','-o','PID,NAME')
        return {int(pid):name for pid,name in re.findall(r'^\s*(\d+)\s+(\S+)\s*$',table,re.M)}
    def open_picker(self):
        self.shell('am','start','-W','-a','android.settings.SOUND_SETTINGS')
        for _ in range(5):
            focus=self.focused_component()
            if not focus or not focus.startswith(SETTINGS+'/'):
                time.sleep(1);continue
            nodes=self.nodes();row=exact_settings_row(nodes,self.bounds)
            if row is not None:
                if self.focused_component()!=focus:raise RuntimeError('Settings page changed')
                self.tap(row);break
            scroll=[n for n in nodes if n.get('package')==SETTINGS and n.get('scrollable')=='true'
                    and n.get('enabled')=='true' and self.bounds(n)]
            if len(scroll)!=1:raise RuntimeError('Unique Settings scroll target not observed')
            a,b,c,d=self.bounds(scroll[0]);x=(a+c)//2
            if self.focused_component()!=focus:raise RuntimeError('Settings page changed before scroll')
            self.shell('input','swipe',str(x),str(b+3*(d-b)//4),str(x),str(b+(d-b)//4),'400')
            time.sleep(.5)
        else:raise RuntimeError('Default notification sound Settings row not observed')
        for _ in range(10):
            if self.focused_component()==SYSTEM_COMPONENT:break
            time.sleep(.5)
        else:raise RuntimeError('Exact built-in ringtone picker not observed')


def diagnose(serial):
    device=SettingsDevice(serial)
    output=PulseOutput()
    inspect_launch(output)
    clients=pulse_list('clients')
    exact=[row for row in clients if emulator_process(row.get('properties',{}).get('application.process.id'),output.emulator_pid)]
    note('actual emulator PA client count before preview',len(exact))
    policy=guest_policy(device.audio());note('guest notification route',policy)
    if not policy['ready']:raise RuntimeError('Normal non-muted speaker notification route not verified')
    default=device.shell('settings','get','system','notification_sound').strip()
    device.open_picker()
    # Quiet settled picker; no host-generated signal, no app notification.
    time.sleep(2)
    initial=observe(device,set())
    if not initial or initial[0]!=SYSTEM_COMPONENT or initial[1] is None:
        raise RuntimeError('Exact native picker checked/eligible concrete row not observed')
    output.capture(lambda:None,'settings-quiet',silent=True)
    before=active_players(device.audio())
    if before:raise RuntimeError('Guest notification playback was not idle before preview')
    preview=observe(device,set())
    if (not preview or preview[0]!=SYSTEM_COMPONENT or preview[1] is None
            or preview[1][0]!=initial[1][0] or preview[3]!=initial[3]
            or device.bounds(preview[1][2])!=device.bounds(initial[1][2])):
        raise RuntimeError('Fresh native preview row changed')
    target=preview[1][0]; observed=set(); errors=[]
    def action():
        if device.focused_component()!=SYSTEM_COMPONENT:raise RuntimeError('Picker focus changed before preview')
        device.tap(preview[1][2])
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            for track in active_players(device.audio())-before:
                if device.process_names().get(track[3]) in ALLOWED_PLAYER:observed.add(track)
            if observed:break
            time.sleep(.1)
    try:
        try:output.capture(action,'settings-preview')
        except RuntimeError as err:errors.append(str(err))
        selected=observe(device,set())
        checked=bool(selected and selected[0]==SYSTEM_COMPONENT and selected[3]==preview[3]
                     and [x[0] for x in selected[2] if x[1]=='true']==[target])
        note('native preview checked',checked)
        note('fresh started notification tracks',sorted(observed))
        post_policy=guest_policy(device.audio());note('post-preview guest route',post_policy)
        if post_policy!=policy or not post_policy['ready']:errors.append('Guest notification output route changed during preview')
        if not checked:errors.append('Native preview selection not verified')
        if not observed:errors.append('Fresh native guest notification playback track not observed')
    finally:
        # Do not commit the changed Settings selection. Verify native setting unchanged.
        if device.focused_component()==SYSTEM_COMPONENT:device.shell('input','keyevent','KEYCODE_BACK')
        unchanged=device.shell('settings','get','system','notification_sound').strip()==default
        note('default notification setting unchanged',unchanged)
        if not unchanged:errors.append('Default notification setting changed')
    if errors:raise RuntimeError('; '.join(errors))
    note('result','PASS native Settings preview -> actual emulator-owned PCM only; app audio NOT RUN')


if __name__=='__main__':
    if len(sys.argv)!=2 or not re.fullmatch(r'emulator-5560',sys.argv[1]):
        raise SystemExit('Exact disposable emulator serial required')
    try:diagnose(sys.argv[1])
    except (RuntimeError,subprocess.SubprocessError,ET.ParseError,OSError) as exc:
        # No raw process environment, dumpsys, XML, command stderr, or settings URI.
        note('FAIL',str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__)
        raise SystemExit(1)
