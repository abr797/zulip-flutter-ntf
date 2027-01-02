"""Disposable API33 built-in Settings output diagnostic. No app or APK under test."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from emulator_audio import PulseOutput, emulator_process, pulse_list, similarity
from native_tone_picker import observe, SYSTEM_COMPONENT, PICKERS

SETTINGS = 'com.android.settings'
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


def headful_session(exe,libraries,env,display,xauthority):
    return (exe=='qemu-system-x86_64' and re.fullmatch(r':\d+(?:\.\d+)?',display or '') is not None
            and bool(xauthority) and env.get('DISPLAY')==display and env.get('XAUTHORITY')==xauthority
            and any(re.fullmatch(r'libpulse\.so\.0(?:\.\d+)*',name) and origin in ('system','SDK') for name,origin in libraries))


def inspect_launch(output):
    xauthority=os.environ.get('XAUTHORITY',''); display=os.environ.get('DISPLAY','')
    try:
        auth=Path(xauthority).stat()
        if auth.st_uid!=os.getuid() or auth.st_mode & 0o077:raise RuntimeError('Private Xvfb authorization not observed')
    except OSError:raise RuntimeError('Private Xvfb authorization not observed') from None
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
        except (OSError,ValueError,KeyError):
            audio_libraries=[];note('actual mapped PA libraries','unavailable')
        if pid==output.emulator_pid:
            actual_headful=headful_session(exe,audio_libraries,env,display,xauthority)
            note('actual headful QEMU with mapped real PA and private X display',actual_headful)
            if not actual_headful:raise RuntimeError('Headful PA-capable binary and X session not observed')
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


def native_preview_args():
    # Native SoundPicker's null EXISTING_URI selects the synthetic picker-local
    # None row when SHOW_SILENT is true (API33 AOSP SoundPicker). No global
    # notification preference is set or passed as an intent argument.
    return ('am','start','-W','-a','android.intent.action.RINGTONE_PICKER',
            '-p','com.android.soundpicker','--ei','android.intent.extra.ringtone.TYPE','2',
            '--ez','android.intent.extra.ringtone.SHOW_DEFAULT','false',
            '--ez','android.intent.extra.ringtone.SHOW_SILENT','true')


def default_setting_value(raw):
    value=raw.removesuffix('\n')
    if (not value or len(value)>2048 or any(ord(char)<32 or ord(char)==127 for char in value)
            or value.casefold().startswith(('error:', 'permission denial', 'exception'))):
        return None
    return value


def initial_silent_choice(rows):
    return [x[0] for x in rows if x[1]=='true']==['None'] and sum(x[0]=='None' for x in rows)==1


def notification_catalog(report):
    # Content CLI emits this for empty or null cursor: no returned rows,
    # not proof the physical MediaStore database is empty.
    if report.strip()=='No result found.':return 0
    rows=report.splitlines()
    if not rows:return None
    ids=set()
    for i,line in enumerate(rows):
        match=re.fullmatch(r'Row: (\d+) _id=(\d+), is_notification=1',line.strip())
        if not match or int(match[1])!=i or int(match[2]) in ids:return None
        ids.add(int(match[2]))
    return len(ids)


class NativePreviewDevice:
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
        # #23 proved PA initialized; the read-only stock URI shape was not
        # recognized. Start a picker-local None, not a global sound change.
        self.shell(*native_preview_args())
        for _ in range(10):
            if self.focused_component()==SYSTEM_COMPONENT:break
            time.sleep(.5)
        else:raise RuntimeError('Exact built-in ringtone picker not observed')
        note('native preview route','standard system notification RINGTONE_PICKER with picker-local None; no Settings navigation claim')


def wait_stock_catalog(device, seconds):
    deadline=time.monotonic()+seconds
    last='not-observed'
    while time.monotonic()<deadline:
        try:
            count=notification_catalog(device.shell('content','query','--user','0',
                '--uri','content://media/internal/audio/media','--projection','_id:is_notification',
                '--where','is_notification=1',timeout=10))
        except (subprocess.SubprocessError,OSError):count=None
        if count!=last:note('internal MediaStore observed notification rows',count if count is not None else 'unavailable');last=count
        if count is not None and count>=2:return count
        time.sleep(3)
    return last if isinstance(last,int) else None


def require_stock_media(device):
    # #24: fresh boot default unset and picker exposed only None. Historical
    # exact API33 precursor #11 got actual stock rows after disposable reboots.
    # Never insert/scan files or modify any setting. Use actual read-only DB
    # rows as readiness and, only on measured insufficient catalog, one reboot.
    initial=wait_stock_catalog(device,45)
    if initial is None:raise RuntimeError('Actual stock notification MediaStore catalog read unavailable')
    if initial>=2:return
    before=device.shell('cat','/proc/sys/kernel/random/boot_id').strip()
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',before):
        raise RuntimeError('Actual disposable boot identity unavailable')
    device.adb('reboot')
    note('catalog recovery','one controlled reboot after measured insufficient stock catalog')
    deadline=time.monotonic()+110
    while time.monotonic()<deadline:
        try:
            boot=device.shell('cat','/proc/sys/kernel/random/boot_id',timeout=5).strip()
            if boot!=before and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot) and device.shell('getprop','sys.boot_completed',timeout=5).strip()=='1':break
        except (subprocess.SubprocessError,OSError):pass
        time.sleep(3)
    else:raise RuntimeError('Actual fresh disposable reboot not verified')
    def prop(name):return device.shell('getprop',name).strip()
    if (prop('ro.kernel.qemu')!='1' or prop('ro.build.version.sdk')!='33' or prop('ro.product.cpu.abi')!='x86_64'
            or prop('ro.build.type')!='userdebug' or prop('ro.build.id')!='TE1A.220922.034'
            or prop('ro.build.version.incremental')!='10940250'
            or not any(prop(key)=='en-US' for key in ('persist.sys.locale','ro.product.locale'))):
        raise RuntimeError('Fresh boot system image identity changed')
    for package in ('io.github.abr797.pulse','com.zulipmobile'):
        if device.shell('pm','list','packages',package).strip():raise RuntimeError('Unexpected app after controlled reboot')
    device.shell('svc','power','stayon','true')
    device.shell('input','keyevent','KEYCODE_WAKEUP')
    device.shell('wm','dismiss-keyguard')
    note('fresh pinned boot verified',True)
    after=wait_stock_catalog(device,60)
    if after is None or after<2:raise RuntimeError('Stock notification catalog still lacks positive readiness after one reboot')


def delivery_preflight(serial):
    """Prove readiness before the predecessor is installed; no preview or app sound."""
    def clean_guest(device):
        props = {'ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64',
                 'ro.build.type':'userdebug','ro.build.id':'TE1A.220922.034',
                 'ro.build.version.incremental':'10940250'}
        if (any(device.shell('getprop',key).strip()!=value for key,value in props.items())
                or not any(device.shell('getprop',key).strip()=='en-US'
                           for key in ('persist.sys.locale','ro.product.locale'))):
            raise RuntimeError('Exact disposable delivery guest identity not observed')
        for package in ('io.github.abr797.pulse','com.zulipmobile'):
            if device.shell('pm','list','packages',package).strip():
                raise RuntimeError('Delivery audio preflight requires no installed app')
    device=NativePreviewDevice(serial)
    clean_guest(device)
    require_stock_media(device)
    device=NativePreviewDevice(serial)
    clean_guest(device)
    output=PulseOutput()
    inspect_launch(output)
    exact=[row for row in pulse_list('clients') if
           emulator_process(row.get('properties',{}).get('application.process.id'),output.emulator_pid)]
    note('actual emulator PA client count before delivery',len(exact))
    policy=guest_policy(device.audio());note('guest notification route',policy)
    default=default_setting_value(device.shell('settings','get','system','notification_sound'))
    if len(exact)!=1 or not policy['ready'] or default in (None,'null'):
        raise RuntimeError('Real delivery requires initialized audio client, ready route and stock default')
    note('actual stock default observed','non-null opaque (value not logged)')
    note('delivery audio readiness PASS','no preview, app playback NOT RUN')


def prepare_preview(serial):
    device=NativePreviewDevice(serial)
    require_stock_media(device)
    device=NativePreviewDevice(serial) # fresh measured display and post-reboot observations
    output=PulseOutput()
    inspect_launch(output)
    exact=[row for row in pulse_list('clients') if
           emulator_process(row.get('properties',{}).get('application.process.id'),output.emulator_pid)]
    note('actual emulator PA client count before preview',len(exact))
    if len(exact)!=1:raise RuntimeError('Actual emulator audio client not uniquely observed')
    # #30 saw positive stock catalog but initial default still unset. Freeze
    # only a settled non-null baseline, as observed before successful #25.
    return device,output,settled_preview_baseline(device)


def preview_baseline(device):
    return (device.focused_component(),guest_policy(device.audio()),
            default_setting_value(device.shell('settings','get','system','notification_sound')))


def baseline_matches(before,after):
    return {name:old==new for name,old,new in zip(('focus','policy','default'),before,after)}


def settled_preview_baseline(device,seconds=60):
    deadline=time.monotonic()+seconds
    last=None; consecutive=0; last_flags=None
    while time.monotonic()<deadline:
        current=preview_baseline(device)
        focus,policy,default=current
        idle=not active_players(device.audio())
        flags={'non_picker_focus':bool(focus and focus.split('/',1)[0] not in PICKERS),
               'normal_speaker':policy['ready'],'default_non_null':default not in (None,'null'),'idle':idle}
        if all(flags.values()):
            consecutive=consecutive+1 if current==last else 1
            last=current
        else:
            consecutive=0;last=None
        report={**flags,'consecutive_exact_reads':consecutive}
        if report!=last_flags:note('settled preview readiness',report);last_flags=report
        if consecutive>=3 and time.monotonic()<=deadline:
            note('default notification setting kind','settled non-null opaque (value not logged)')
            return current
        time.sleep(3)
    raise RuntimeError('Settled non-null default, normal speaker, original focus and idle baseline not verified')


def native_preview_once(device,output,baseline,excluded,expected):
    focus,policy,default=baseline
    matches=baseline_matches(baseline,preview_baseline(device))
    note('pre-preview frozen baseline matches',matches)
    if not all(matches.values()) or active_players(device.audio()):
        raise RuntimeError('Frozen native preview baseline changed or playback not idle')
    note('guest notification route',policy)
    errors=[]; observed=set(); wave=None
    try:
        device.open_picker()
        # Quiet settled picker; no host-generated signal, no app notification.
        time.sleep(2)
        initial=observe(device,excluded)
        if (not initial or initial[0]!=SYSTEM_COMPONENT or initial[1] is None
                or not initial_silent_choice(initial[2])
                or (expected is not None and initial[1][0]!=expected)):
            raise RuntimeError('Exact native picker-local None and expected concrete row not observed')
        output.capture(lambda:None,'settings-quiet',silent=True)
        before=active_players(device.audio())
        if before:raise RuntimeError('Guest notification playback was not idle before preview')
        preview=observe(device,excluded)
        if (not preview or preview[0]!=SYSTEM_COMPONENT or preview[1] is None
                or not initial_silent_choice(preview[2]) or preview[1][0]!=initial[1][0] or preview[3]!=initial[3]
                or device.bounds(preview[1][2])!=device.bounds(initial[1][2])):
            raise RuntimeError('Fresh native preview row changed')
        target=preview[1][0]
        def action():
            if device.focused_component()!=SYSTEM_COMPONENT:raise RuntimeError('Picker focus changed before preview')
            device.tap(preview[1][2])
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                for track in active_players(device.audio())-before:
                    if device.process_names().get(track[3]) in ALLOWED_PLAYER:observed.add(track)
                if observed:break
                time.sleep(.1)
        try:wave=output.capture(action,'settings-preview')
        except RuntimeError as err:errors.append(str(err))
        selected=observe(device,excluded)
        checked=bool(selected and selected[0]==SYSTEM_COMPONENT and selected[3]==preview[3]
                     and [x[0] for x in selected[2] if x[1]=='true']==[target]
                     and sum(x[0]==target for x in selected[2])==1)
        note('native preview checked',checked)
        note('fresh started notification tracks',sorted(observed))
        post_policy=guest_policy(device.audio());note('post-preview guest route',post_policy)
        if post_policy!=policy or not post_policy['ready']:errors.append('Guest notification output route changed during preview')
        if not checked:errors.append('Native preview selection not verified')
        if not observed:errors.append('Fresh native guest notification playback track not observed')
    except RuntimeError as err:errors.append(str(err))
    finally:
        # Do not commit the changed Settings selection. Verify native setting unchanged.
        if device.focused_component()==SYSTEM_COMPONENT:
            device.shell('input','keyevent','KEYCODE_BACK')
        else:errors.append('Exact picker focus lost before explicit cancellation')
        restored=False
        for _ in range(12):
            if device.focused_component()==focus and not active_players(device.audio()):
                restored=True
                break
            time.sleep(.5)
        note('native picker cancellation and idle original focus verified',restored)
        if not restored:errors.append('Picker cancellation/original idle focus not observed')
        matches=baseline_matches(baseline,preview_baseline(device))
        note('post-preview frozen baseline matches',matches)
        if not all(matches.values()):errors.append('Frozen focus, audio route or notification setting changed')
    if errors:raise RuntimeError('; '.join(errors))
    if wave is None:raise RuntimeError('No verified native preview waveform')
    return target,wave


def diagnose(serial):
    device,output,baseline=prepare_preview(serial)
    native_preview_once(device,output,baseline,set(),None)
    note('result','PASS native system ringtone preview -> actual emulator-owned PCM only; app audio NOT RUN')


def preview_repeat_metrics(groups):
    # The same full-burst alignment and unrounded thresholds as the mandatory
    # delivery verifier, but only two native preview choices. Never app PASS.
    if set(groups)!={'a','b'} or any(len(v)!=2 or any(w is None for w in v) for v in groups.values()):
        raise RuntimeError('Expected exactly two captures per distinct native preview choice')
    within={k:similarity(*v) for k,v in groups.items()}
    cross=max(similarity(a,b) for a in groups['a'] for b in groups['b'])
    metrics={k:round(v,3) for k,v in {**within,'a/b':cross}.items()}
    note('actual preview repeat metrics',metrics)
    if min(within.values())<.85 or cross>.65:
        raise RuntimeError('Native previews ambiguous/nonrepeatable: '+str(metrics))
    return metrics


def repeat_preview(serial):
    device,output,baseline=prepare_preview(serial)
    note('preview phase','A1')
    a,one=native_preview_once(device,output,baseline,set(),None)
    note('preview phase','A2')
    same_a,two=native_preview_once(device,output,baseline,set(),a)
    if not a or same_a!=a:raise RuntimeError('First preview choice not repeated')
    note('preview phase','B1')
    b,three=native_preview_once(device,output,baseline,{a},None)
    if not b or b==a:raise RuntimeError('Second preview choice not distinct')
    note('preview phase','B2')
    same_b,four=native_preview_once(device,output,baseline,{a},b)
    if same_b!=b:raise RuntimeError('Second preview choice not repeated')
    preview_repeat_metrics({'a':(one,two),'b':(three,four)})
    note('result','PASS two distinct repeated native system previews and four quiet controls only; app audio NOT RUN')


if __name__=='__main__':
    if len(sys.argv) not in (2,3) or not re.fullmatch(r'emulator-5560',sys.argv[1]) or (len(sys.argv)==3 and sys.argv[2] not in ('--delivery-preflight','--preview-repeat')):
        raise SystemExit('Exact disposable emulator serial required')
    try:
        if len(sys.argv)==3 and sys.argv[2]=='--delivery-preflight':delivery_preflight(sys.argv[1])
        elif len(sys.argv)==3:repeat_preview(sys.argv[1])
        else:diagnose(sys.argv[1])
    except (RuntimeError,subprocess.SubprocessError,ET.ParseError,OSError) as exc:
        # No raw process environment, dumpsys, XML, command stderr, or settings URI.
        note('FAIL',str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__)
        raise SystemExit(1)
