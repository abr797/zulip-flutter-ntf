"""PRODUCT-02 black-box Android UI actions, on the one disposable signed APK."""
import re
import time
from clipboard_probe import matches_report, probe_action, stream_nodes

APP='io.github.abr797.pulse'
SYSTEM='com.android.systemui'
ROW_ID=SYSTEM+':id/expandableNotificationRow'


def _geometry(node):
    bounds=list(map(int,re.findall(r'-?\d+',node.get('bounds',''))))
    return bounds if len(bounds)==4 and 0<=bounds[0]<bounds[2] and 0<=bounds[1]<bounds[3] else None


def exact_notice_row(nodes,title,body):
    rows=[n for n in nodes if n.get('package')==SYSTEM and n.get('resource-id')==ROW_ID and _geometry(n)]
    # Ignore group/summary containers which wrap independent notifications.
    leaves=[n for n in rows if not any(other is not n and other in n.iter('node') for other in rows)]
    def contains_pair(row):
        outer=_geometry(row)
        labels=set()
        for node in row.iter('node'):
            inner=_geometry(node)
            if (node.get('package')==SYSTEM and inner and
                outer[0]<=inner[0]<inner[2]<=outer[2] and outer[1]<=inner[1]<inner[3]<=outer[3]):
                labels.add(node.get('text'))
        return {title,body}<=labels
    matches=[n for n in leaves if contains_pair(n)]
    return matches[0] if len(matches)==1 else None


def exact_report(value,forbidden):
    """Report schema and allowed values are independent expected UI contract."""
    lines=value.split('\n')
    flags=r'(?:Yes|No|Unknown)'
    category=r'(?:Enabled|Blocked|Not yet created|Unknown)'
    stamp=r'(?:Unknown|\d{4}-\d{2}-\d{2}T[0-9:.]+Z)'
    patterns=[r'pulse 30\.0\.276',
        r'Connection: Connected',r'Subscription configured: Yes',
        r'Android notification permission: Yes',r'Message notification categories \(app-wide\):',
        *[f'{p}: {category}' for p in ('Minimum','Low','Default','High','Maximum')],
        *[f'{p}: {flags}' for p in ('Power saver','Exempt from battery optimizations','Background restricted')],
        r'Observations in current worker \(UTC\):',
        f'Last connection: {stamp}',rf'Last accepted event \(not display\): {stamp}',
        r'Last error category: (?:Unknown|Local checkpoint|Stream / transport|Stream ended|Display request failed|Notification permission denied|Notification category blocked)',
        r'Local test \(current session\): Submitted to Android']
    return (len(lines)==len(patterns) and all(re.fullmatch(p,line) for p,line in zip(patterns,lines))
            and not any(secret and secret in value for secret in forbidden))


def package_channel_rows(report):
    """Scope channel records to the unique live pulse package."""
    section=re.search(r'(?ms)^ *PackagePreferences:[ \t]*\n(.*?)^ *Restored without uid:',report)
    if not section: raise RuntimeError('Live OS package preference section not observed')
    data=section[1]
    headers=list(re.finditer(r'(?m)^ *AppSettings: ([\w.]+) \(([^)]+)\)[^\n]*$',data))
    matches=[i for i,h in enumerate(headers) if h[1]==APP]
    if len(matches)!=1 or not headers[matches[0]][2].isdigit():
        raise RuntimeError('Unique live pulse OS package preference record not observed')
    index=matches[0]
    block=data[headers[index].end():headers[index+1].start() if index+1<len(headers) else len(data)]
    return [line.strip() for line in block.splitlines() if line.strip().startswith('NotificationChannel{')]


def channel_preferences(report):
    result={}
    for line in package_channel_rows(report):
        identity=re.match(r"NotificationChannel\{mId='([^']+)'",line)
        sound=re.findall(r"\bmSound=([^,}]+)",line)
        importance=re.findall(r"\bmImportance=([0-5])(?=[,}])",line)
        bypass=re.findall(r"\bmBypassDnd=(true|false)(?=[,}])",line)
        if not identity or len(sound)!=1 or len(importance)!=1 or len(bypass)!=1:
            raise RuntimeError('Unparseable OS channel preferences')
        if identity[1] in result: raise RuntimeError('Duplicate OS channel identity')
        result[identity[1]]=(sound[0],int(importance[0]),bypass[0],line)
    if not result: raise RuntimeError('No live OS channel preferences')
    return result


def sound_transition(before,after):
    key='ntf-message-3'
    if set(before)!=set(after) or key not in before: return False
    if any(before[k]!=after[k] for k in before if k!=key): return False
    old,new=before[key],after[key]
    if old[0] in ('null',"'null'") or new[0] not in ('null',"'null'") or old[1:3]!=new[1:3] or new[2]!='false':
        return False
    lock=lambda line: re.search(r'\bmUserLockedFields=([0-9a-fA-F]+)(?=[,}])',line)
    old_lock,new_lock=lock(old[3]),lock(new[3])
    if not old_lock or not new_lock or int(new_lock[1],16)!=(int(old_lock[1],16)|0x20): return False
    def stable(line):
        return re.sub(r"\bm(?:Sound|UserLockedFields)=[^,}]+",'',line)
    return stable(old[3])==stable(new[3])


def message_channel_states(report):
    """Read live pulse-owned preference records; absent is not unknown."""
    states=dict.fromkeys(range(1,6))
    observed=set()
    for line in package_channel_rows(report):
        if not re.match(r"^ *NotificationChannel\{mId='ntf-message-",line): continue
        identity=re.match(r"^ *NotificationChannel\{mId='ntf-message-([1-5])'",line)
        importance=re.findall(r'\bmImportance=([0-5])(?=[,}])',line)
        if not identity or len(importance)!=1 or 'mDeleted=true' in line:
            raise RuntimeError('Unparseable live pulse message category record')
        priority=int(identity[1])
        if priority in observed: raise RuntimeError('Duplicate live pulse message category record')
        observed.add(priority)
        states[priority]=int(importance[0])
    return states


def active_default_interception(report,key):
    """Return the exact API33 live p3 record interception state or unknown."""
    sections=list(re.finditer(r'(?m)^  Notification List:[ \t]*$',report))
    if len(sections)!=1 or len(key.split('|'))<4 or key.split('|')[1]!=APP:
        return None
    # NotificationManagerService lists active records at four spaces, with
    # six-space fields and a two-space terminator. Archive/enqueued/ranking
    # may mention the same event, but cannot prove a live interception.
    tail=report[sections[0].end()+1:]
    boundary=re.search(r'(?m)^(?: {0,2}\S| {0,2}$)',tail)
    if boundary is None: return None
    active=tail[:boundary.start()]
    rows=list(re.finditer(r'(?m)^    NotificationRecord\([^\n]*$',active))
    matches=[]
    for i,header in enumerate(rows):
        body=active[header.end():rows[i+1].start() if i+1<len(rows) else len(active)]
        keys=re.findall(r'(?m)^      key=([^\r\n]+)$',body)
        if key not in keys: continue
        if keys!=[key] or not re.search(r'\bpkg='+re.escape(APP)+r'\s',header[0]) or not re.search(r'\bimportance=3 key='+re.escape(key)+r': ',header[0]):
            return None
        fields=re.findall(r'(?m)^      mIntercept=([^\r\n]*)$',body)
        channels=re.findall(r"(?m)^      effectiveNotificationChannel=NotificationChannel\{mId='([^']+)'",body)
        if fields not in (['true'],['false']) or channels!=['ntf-message-3']: return None
        matches.append(fields[0]=='true')
    return matches[0] if len(matches)==1 else None


def wait_until(read,description,seconds=45):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        result=read()
        if result is not None and result is not False and (not isinstance(result,(set,list,tuple,dict)) or result):
            return result
        time.sleep(1)
    raise RuntimeError('Not observed: '+description)


class DeviceUx:
    """Reuse the reviewed baseline ADB and UIAutomator public interfaces."""
    def __init__(self,g,control,chooser,accounts,wait_state,notice_record,pending_intent):
        self.adb=g['adb']; self.nodes=g['nodes']; self.label=g['label']; self.tap=g['tap']
        self.ui_dump_status=lambda:g.get('last_dump_status','unavailable')
        self.private_nodes=lambda:stream_nodes(self.adb)
        self.control=control; self.chooser=chooser; self.accounts=accounts
        self.wait_state=wait_state; self.notice_record=notice_record; self.pending_intent=pending_intent; self.activity=g['APP']
        sizes=re.findall(r'(?m)^\s*(?:Physical|Override) size:\s*(\d+)x(\d+)\s*$',self.adb('shell','wm','size'))
        if not sizes: raise RuntimeError('Actual Android display size not observed')
        self.width,self.height=map(int,sizes[-1])

    def candidates(self,text,*,package=APP,clickable=False):
        result=[]
        for n in self.nodes():
            if n.get('package')!=package or (clickable and n.get('clickable')!='true'): continue
            if text!=self.label(n) and text not in self.label(n).splitlines(): continue
            bounds=self.bounds(n)
            if bounds: result.append(n)
        return result

    def bounds(self,n):
        values=list(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
        return values if len(values)==4 and 0<=values[0]<values[2]<=self.width and 0<=values[1]<values[3]<=self.height else None

    def _ui_failure_context(self,expected,package):
        # Record only fixed screen/action names and structural counts, never
        # the UI dump or arbitrary rendered content.
        known=('Inbox','Channels','DMs','Menu','Topics','Settings',
               'Notification sound','Diagnostics','Test notification',
               'Pinned messages (1)','Pin message','Unpin message',
               'Forward message','Forward to…','Choose topic','Send','Clear',
               'No matching channels or topics.','Could not fetch message to forward',
               'Report copied','Default priority','Allow notifications',
               'Show notifications','Turn off notifications')
        try:
            nodes=[n for n in self.nodes() if self.bounds(n)]
            target=[n for n in nodes if n.get('package')==package]
            labels={part for n in target for part in self.label(n).splitlines()}
            diagnostic={
                'app_nodes':sum(n.get('package')==APP for n in nodes),
                'settings_nodes':sum(n.get('package')=='com.android.settings' for n in nodes),
                'system_nodes':sum(n.get('package')==SYSTEM for n in nodes),
                'exact_matches':sum(expected in self.label(n).splitlines() for n in target),
                'contains_matches':sum(expected in self.label(n) for n in target),
                'scrollable':sum(n.get('scrollable')=='true' for n in target),
                'known_labels':[label for label in known if label in labels],
                'dump_status':self.ui_dump_status(),
            }
            if not nodes:
                try: focused=self.focused_component()
                except Exception: focused=None
                diagnostic.update(focus_known=focused is not None,
                    focused_app=bool(focused and focused.startswith(APP+'/')),
                    focused_permission_controller=bool(focused and focused.split('/',1)[0] in
                        {'com.android.permissioncontroller','com.google.android.permissioncontroller'}))
            print('UI observation diagnostic:',diagnostic,flush=True)
        except Exception as error:
            print('UI observation diagnostic unavailable:',type(error).__name__,flush=True)

    def node(self,text,*,package=APP,clickable=False,bottom=False,seconds=45):
        def read():
            nodes=self.candidates(text,package=package,clickable=clickable)
            if bottom and nodes:
                bottom_y=max(self.bounds(n)[1] for n in nodes)
                lowest=[n for n in nodes if self.bounds(n)[1]==bottom_y]
                return lowest[0] if len(lowest)==1 else None
            return nodes[0] if len(nodes)==1 else None
        try:
            return wait_until(read,text,seconds)
        except RuntimeError:
            self._ui_failure_context(text,package)
            raise

    def click(self,text,**kwargs):
        self.tap(self.node(text,**kwargs))

    def contains(self,text,seconds=45):
        try:
            return wait_until(lambda:next((n for n in self.nodes() if n.get('package')==APP
                and text in self.label(n) and self.bounds(n)),None),text,seconds)
        except RuntimeError:
            self._ui_failure_context(text,APP)
            raise

    def back(self):
        self.adb('shell','input','keyevent','KEYCODE_BACK')

    def reveal_channel_message(self,uid):
        # A channel feed has multiple topics; the first fixture message need
        # not fit in the viewport. Keep the same exact rendered body check and
        # reach it only by bounded ordinary gesture on a confirmed feed.
        marker=f'QA channel {uid}'
        neighbors=(f'QA Unicode {uid}',f'QA empty {uid}',
                   'QA neighbor channel','QA neighbor Unicode','QA neighbor empty')
        swipes=0
        diagnostic={}
        def read():
            nonlocal swipes
            nodes=[n for n in self.nodes() if n.get('package')==APP and self.bounds(n)]
            matches=[n for n in nodes if marker in self.label(n)]
            if matches: return matches[0]
            viewports=[n for n in nodes if n.get('scrollable')=='true'
                       and any(c.get('package')==APP and self.bounds(c)
                               and any(label in self.label(c) for label in neighbors)
                               for c in n.iter('node'))]
            diagnostic.update(viewports=len(viewports), swipes=swipes)
            if len(viewports)==1 and swipes<3:
                a,b,c,d=self.bounds(viewports[0])
                x=str((a+c)//2)
                self.adb('shell','input','swipe',x,str(b+(d-b)//4),
                         x,str(b+3*(d-b)//4),'400')
                swipes+=1
                diagnostic['swipes']=swipes
            return None
        try:
            return wait_until(read,'rendered account-specific channel message')
        except RuntimeError:
            print('Channel feed observation diagnostic:',diagnostic,flush=True)
            raise

    def pin_header(self,preview):
        # Flutter exposes the preview and count together; its separate tooltip
        # is not necessarily serialized by API33 UIAutomator.
        diagnostic={}
        expected=preview+' 1'
        def read():
            matches=[n for n in self.nodes() if n.get('package')==APP
                     and n.get('clickable')=='true' and n.get('enabled')=='true'
                     and self.bounds(n) and any(' '.join(n.get(key,'').split())==expected
                        for key in ('text','content-desc'))]
            diagnostic.update(matches=len(matches))
            return matches[0] if len(matches)==1 else None
        try:
            return wait_until(read,'one actionable pinned message preview with count 1')
        except RuntimeError:
            print('Pinned header observation diagnostic:',diagnostic,flush=True)
            raise

    def long_press(self,text):
        # The compact pin header repeats the exact message preview; the actual
        # bubble is below it. The expected action sheet checks message role.
        a,b,c,d=self.bounds(self.node(text,bottom=text.startswith('QA channel ')))
        x,y=str((a+c)//2),str((b+d)//2)
        self.adb('shell','input','swipe',x,y,x,y,'750')

    def home_tab(self,text):
        self.click(text,clickable=True,bottom=True)

    def input_field(self,text=None,*,focused=False,expected_value=None):
        channel_search=text=='Find channels and topics'
        diagnostic={}
        def read():
            app=[n for n in self.nodes() if n.get('package')==APP and self.bounds(n)]
            fields=[n for n in app if n.get('class')=='android.widget.EditText']
            if channel_search:
                # The actual Flutter text field exposes its name as an Android
                # accessibility hint; UIAutomator can omit that hint from XML.
                # Require the selected tab, exact named title and identified
                # panel before accepting its sole visible, enabled edit field.
                titles=[n for n in app if n.get('resource-id')=='home-page-title'
                        and self.label(n)=='Channels']
                tabs=[n for n in app if n.get('selected')=='true'
                      and n.get('clickable')=='true' and self.label(n)=='Channels']
                panels=[n for n in app if n.get('resource-id')=='home-page-content']
                diagnostic.clear()
                diagnostic.update(titles=len(titles), tabs=len(tabs),
                                  panels=len(panels), edits=len(fields))
                if not (len(titles)==len(tabs)==len(panels)==len(fields)==1):
                    return None
                field=fields[0]
                inside=any(n is field for n in panels[0].iter('node'))
                enabled=field.get('enabled')=='true'
                non_password=field.get('password')!='true'
                focus_matches=not focused or field.get('focused')=='true'
                value_matches=expected_value is None or field.get('text','')==expected_value
                diagnostic.update(inside_panel=inside, enabled=enabled,
                                  non_password=non_password, focus_matches=focus_matches,
                                  value_matches=value_matches)
                return field if inside and enabled and non_password and focus_matches and value_matches else None
            if text is not None: fields=[n for n in fields if text in self.label(n)]
            return fields[0] if len(fields)==1 else None
        description='unique editable field'
        if focused: description='focused Channels search field'
        if expected_value is not None: description='exact Channels search field value'
        try:
            return wait_until(read,description)
        except RuntimeError:
            if channel_search:
                # Only structural counts/flags, never field values or UI trees.
                print('Channels search locator diagnostic:',diagnostic,flush=True)
            raise

    def enter(self,text,*,hint=None):
        self.tap(self.input_field(hint))
        self.adb('shell','input','text',text.replace(' ','%s'))
        self.hide_keyboard()

    def hide_keyboard(self):
        if 'mInputShown=true' in self.adb('shell','dumpsys','input_method'):
            self.back()

    def switch(self,uid):
        self.chooser()
        account=next(a for a in self.accounts if a['login']['user_id']==uid)
        email=account['login']['email']
        def row():
            candidates=[n for n in self.nodes() if n.get('package')==APP
                and n.get('clickable')=='true' and email in self.label(n) and self.bounds(n)]
            return candidates[0] if len(candidates)==1 else None
        self.tap(wait_until(row,'unique account chooser row'))
        self.node('Inbox',bottom=True,seconds=90)

    def restart(self):
        self.adb('shell','am','force-stop',APP)
        launch=self.adb('shell','am','start','-W','-n',self.activity)
        try:
            self.node('Inbox',bottom=True,seconds=90)
        except RuntimeError:
            print('Restart launch diagnostic:',{
                'status_ok':bool(re.search(r'(?m)^Status: ok *$',launch or '')),
                'activity_reported':bool(re.search(r'(?m)^Activity: '+re.escape(APP)+r'/',launch or '')),
            },flush=True)
            raise

    def search(self,query,*,clear=False):
        if clear: self.click('Clear',clickable=True)
        self.tap(self.input_field('Find channels and topics',expected_value=''))
        self.input_field('Find channels and topics',focused=True)
        self.adb('shell','input','text',query.replace(' ','%s'))
        self.input_field('Find channels and topics',expected_value=query)
        self.hide_keyboard()

    def click_search_result(self,title,*,channel=None):
        # The editable field also reports the exact search query as its text.
        # Only a unique actionable result inside the identified panel can be
        # tapped. The topic row must also name the expected parent channel.
        self.input_field('Find channels and topics',expected_value=title)
        expected=title if channel is None else title+' '+channel
        diagnostic={}
        def read():
            nodes=self.nodes()
            panels=[n for n in nodes if n.get('package')==APP
                    and n.get('resource-id')=='home-page-content' and self.bounds(n)]
            diagnostic.clear()
            diagnostic.update(panels=len(panels))
            if len(panels)!=1: return None
            matches=[n for n in panels[0].iter('node') if n.get('package')==APP
                     and n.get('class')!='android.widget.EditText'
                     and n.get('clickable')=='true' and n.get('enabled')=='true'
                     and self.bounds(n) and ' '.join(self.label(n).split())==expected]
            diagnostic.update(matches=len(matches))
            return matches[0] if len(matches)==1 else None
        try:
            self.tap(wait_until(read,'unique channel search result row'))
        except RuntimeError:
            print('Channels result locator diagnostic:',diagnostic,flush=True)
            raise

    def open_channels(self):
        self.home_tab('Channels')
        self.input_field('Find channels and topics')

    def wait_route(self,after,uid,topic):
        def expected(s):
            for read in s['navigation_reads']:
                if read['serial']<=after or read['user']!=uid: continue
                narrow=read['narrow']
                if not any(t['operator'] in {'channel','stream'} and str(t['operand'])=='42' for t in narrow): continue
                topics=[t['operand'] for t in narrow if t['operator']=='topic']
                if topics==([] if topic is None else [topic]): return True
            return False
        self.wait_state(expected,'actual account-scoped channel/topic narrow')

    def open_topic(self,uid=102):
        self.open_channels()
        self.search('qa-topic')
        before=self.control('/stats')['navigation_serial']
        self.click_search_result('qa-topic',channel='qa-channel')
        self.wait_route(before,uid,'qa-topic')
        self.contains(f'QA channel {uid}')

    def action(self,target,action):
        self.long_press(target)
        self.click(action)

    def expect_action(self,target,action):
        self.long_press(target)
        self.node(action)
        self.back()

    def navigation(self):
        self.open_channels()
        self.search('qa-channel')
        before=self.control('/stats')['navigation_serial']
        self.click_search_result('qa-channel')
        self.wait_route(before,102,None)
        self.reveal_channel_message(102)
        self.back()
        self.search('neighbor',clear=True)
        self.node('No matching channels or topics.')
        self.search('qa-topic',clear=True)
        before=self.control('/stats')['navigation_serial']
        self.click_search_result('qa-topic',channel='qa-channel')
        self.wait_route(before,102,'qa-topic')
        self.contains('QA channel 102')
        self.click('Topics',clickable=True)
        self.action('qa-topic','Pin topic')
        self.expect_action('qa-topic','Unpin topic')
        self.restart()
        self.open_channels()
        self.search('qa-topic')
        self.click_search_result('qa-topic',channel='qa-channel')
        self.click('Topics',clickable=True)
        self.expect_action('qa-topic','Unpin topic')
        self.back(); self.back()
        self.switch(101)
        self.open_topic(101)
        self.click('Topics',clickable=True)
        self.expect_action('qa-topic','Pin topic')
        self.back(); self.back()
        self.switch(102)
        self.open_topic()
        self.click('Topics',clickable=True)
        self.action('qa-topic','Unpin topic')
        self.expect_action('qa-topic','Pin topic')
        print('SEARCH-02 name-only channel/topic routing and body-negative; NAV-04 topic pin/reload/unpin PASS',flush=True)

    def dm_pins(self,logout_isolation):
        group='QA First, QA Sender'
        self.home_tab('DMs')
        self.action('QA Sender','Pin conversation')
        self.action(group,'Pin conversation')
        self.node('Pinned')
        self.expect_action(group,'Unpin conversation')
        self.expect_action('QA Sender','Unpin conversation')
        self.restart()
        self.home_tab('DMs')
        self.expect_action(group,'Unpin conversation')
        self.expect_action('QA Sender','Unpin conversation')
        self.switch(101)
        self.home_tab('DMs')
        self.expect_action('QA Sender','Pin conversation')
        self.action('QA Sender','Pin conversation')
        self.home_tab('Inbox')
        self.open_topic(101)
        self.action('QA channel 101','Pin message')
        self.click('Topics',clickable=True)
        self.action('qa-topic','Pin topic')
        self.back(); self.back()
        self.home_tab('Inbox')
        logout_isolation(with_tap=False)
        self.home_tab('DMs')
        self.expect_action('QA Sender','Pin conversation')
        self.open_topic(101)
        self.expect_action('QA channel 101','Pin message')
        self.click('Topics',clickable=True)
        self.expect_action('qa-topic','Pin topic')
        self.back(); self.back()
        self.switch(102)
        self.home_tab('DMs')
        self.action(group,'Unpin conversation')
        self.action('QA Sender','Unpin conversation')
        self.expect_action('QA Sender','Pin conversation')
        print('NAV-03 direct/group pin/restart/account isolation/unpin PASS',flush=True)

    def check_forward_counts(self,expected):
        counts=self.control('/stats')
        if counts['forward_posts']!={'101':[],'102':expected} or counts['post_attempts']!={'101':0,'102':1}:
            raise RuntimeError('Unexpected authenticated send during forwarding phase')

    def forward_picker(self):
        self.action('QA channel 102','Forward message')
        self.contains('Forward to…')
        self.contains('Links do not grant access.')

    def message_actions(self):
        self.open_topic()
        self.action('QA channel 102','Pin message')
        self.pin_header('QA channel 102')
        self.restart()
        self.open_topic()
        self.pin_header('QA channel 102')
        self.back()
        self.switch(101)
        self.open_topic(101)
        self.expect_action('QA channel 101','Pin message')
        self.back()
        self.switch(102)
        self.open_topic()
        self.tap(self.pin_header('QA channel 102'))
        self.node('Pinned messages (1)')
        serial=self.control('/stats')['numeric_serial']
        self.click('QA channel 102',clickable=True)
        self.wait_state(lambda s:any(r['serial']>serial and r['user']==102 and r['anchor']==10201 and any(t['operator']=='topic' and t['operand']=='qa-topic' for t in r['narrow'])
            for r in s['numeric_reads']),'actual pinned message numeric anchor')
        # Forward to the ordinary DM composer; no API write until explicit Send.
        self.forward_picker()
        self.back()
        self.check_forward_counts([])
        self.forward_picker()
        self.click('DMs',clickable=True)
        self.click('QA Sender')
        self.contains('QA channel 102')
        self.contains('```quote')
        self.check_forward_counts([])
        self.click('Send',clickable=True)
        self.hide_keyboard()
        self.wait_state(lambda s:s['forward_posts']['102']==['dm'] and s['catalog_ack']['102']>=0,
                        'one explicit same-account DM forward acknowledged by actual events')
        self.check_forward_counts(['dm'])
        self.contains('QA channel 102')
        self.back()
        self.pin_header('QA channel 102')
        self.forward_picker()
        self.click('Channels',clickable=True)
        self.click('qa-channel',clickable=True)
        self.contains('Choose topic — #qa-channel')
        self.enter('qa-forward')
        self.click('Choose topic',clickable=True)
        self.contains('```quote')
        self.check_forward_counts(['dm'])
        self.click('Send',clickable=True)
        self.hide_keyboard()
        self.wait_state(lambda s:s['forward_posts']=={'101':[],'102':['dm','topic']} and s['catalog_ack']['102']>=1,
                        'one explicit topic forward acknowledged and account isolation')
        self.check_forward_counts(['dm','topic'])
        self.back()
        # Real refused raw source fetch, not stale cached content.
        if self.control('/ux-raw',{'user':102,'deny':True})!={'ok':True}: raise RuntimeError('Source-denial fixture unavailable')
        try:
            self.action('QA channel 102','Forward message')
            self.contains('Could not fetch message to forward')
            self.back()
            self.back()
            self.check_forward_counts(['dm','topic'])
        finally:
            self.control('/ux-raw',{'user':102,'deny':False})
        self.action('QA channel 102','Unpin message')
        self.expect_action('QA channel 102','Pin message')
        print('MSG-01 cancel, explicit DM/topic send and refusal; MSG-03 pin/restart/unpin PASS',flush=True)

    def settings(self):
        self.click('Menu',clickable=True)
        self.click('Settings',clickable=True)
        self.contains('Notification connection')

    def shade(self,title,body):
        self.adb('shell','cmd','statusbar','expand-notifications')
        try:
            wait_until(lambda:exact_notice_row(self.nodes(),title,body),'exact SystemUI notification row')
        finally:
            self.adb('shell','cmd','statusbar','collapse')

    def test_keys(self):
        return {key for key in self.adb('shell','cmd','notification','list').splitlines() if APP in key and ':test:' in key}

    @staticmethod
    def _component(value):
        package, cls=value.split('/',1)
        return package+'/'+(package+cls if cls.startswith('.') else cls)

    def focused_component(self):
        # The activity/task dump can contain several resumed records. The
        # input window, not the set of resumed tasks, receives the user tap.
        report=self.adb('shell','dumpsys','window')
        values=re.findall(r'^\s*mCurrentFocus=(.+)$',report,re.MULTILINE)
        matches=[re.fullmatch(r'Window\{\S+ u\d+ ([\w.]+/[\w.$]+)\}',value.strip())
                 for value in values]
        if not matches or not all(matches): return None
        components={self._component(match.group(1)) for match in matches}
        return next(iter(components)) if len(components)==1 else None

    def default_category_switch(self):
        return self.category_switch('ntfy messages (default priority)')

    def category_switch(self, title):
        # Actual focused category with unique master switch; never tap an
        # arbitrary row. Caller must verify the exact target-only transition.
        default=title.casefold()
        if not re.fullmatch(r'ntfy messages \((?:minimum|low|default|high|maximum) priority\)|individual sound [0-9a-f]{12}',default):
            raise RuntimeError('Unexpected notification category identity')
        other={f'ntfy messages ({p} priority)' for p in ('minimum','low','default','high','maximum')}-{default}
        qualified_label='all '+default+' notifications'
        labels={'allow notifications','show notifications',qualified_label}
        diagnostic={}
        def words(n):
            return {part.strip().casefold() for key in ('text','content-desc')
                    for part in n.get(key,'').splitlines() if part.strip()}
        def read():
            nodes=[n for n in self.nodes() if n.get('package')=='com.android.settings' and self.bounds(n)]
            focused=self.focused_component()
            focused_settings=bool(focused and focused.startswith('com.android.settings/'))
            visible=set().union(*(words(n) for n in nodes))
            category_visible=default in visible or qualified_label in visible
            wrong=(any(name in visible or 'all '+name+' notifications' in visible for name in other)
                   or any(re.fullmatch(r'(?:all )?individual sound [0-9a-f]{12}(?: notifications)?',word)
                          and word not in (default,qualified_label) for word in visible))
            # Associate each exact master label with its nearest actionable
            # row. Never widen to a screen/list ancestor to find a switch.
            parents={child:parent for parent in nodes for child in list(parent)}
            def is_switch(n):
                return (n.get('package')=='com.android.settings' and self.bounds(n)
                        and n.get('checkable')=='true'
                        and (n.get('class')=='android.widget.Switch'
                             or n.get('resource-id','').endswith(':id/switch_widget')))
            matches=set()
            ambiguous=False
            for label_node in nodes:
                if not words(label_node)&labels: continue
                row=label_node
                while row is not None and row.get('clickable')!='true' and not is_switch(row):
                    row=parents.get(row)
                if row is None or row.get('scrollable')=='true':
                    ambiguous=True
                    continue
                choices=[c for c in row.iter('node') if is_switch(c)]
                if len(choices)!=1: ambiguous=True
                else: matches.add(choices[0])
            selected=next(iter(matches)) if not ambiguous and len(matches)==1 else None
            ready=(selected is not None and selected.get('checked')=='true'
                   and selected.get('enabled')=='true')
            diagnostic.update(focus_known=focused is not None, focused_settings=focused_settings,
                              category_identified=category_visible,
                              settings_nodes=len(nodes),
                              category_name_visible=default in visible, wrong_category=wrong,
                              master_label=bool(visible&labels), switches=len(matches),
                              ambiguous=ambiguous, ready=ready,
                              turn_off_label='turn off notifications' in visible)
            return selected if focused_settings and category_visible and not wrong and ready else None
        try:
            return wait_until(read,'focused OS category screen with exact identity and unique enabled master switch')
        except RuntimeError:
            print('OS category screen observation diagnostic:',diagnostic,flush=True)
            raise

    def category_states(self):
        return message_channel_states(self.adb('shell','dumpsys','notification','--noredact'))

    def disable_default_category(self,original):
        self.tap(self.default_category_switch())
        observed=None
        def exact_transition():
            nonlocal observed
            observed=self.category_states()
            return observed=={**original,3:0}
        try:
            wait_until(exact_transition,'specific default OS category disabled; all others preserved')
        except RuntimeError:
            print('OS category transition diagnostic:',{'before':original,'after':observed},flush=True)
            raise
        if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=true',self.adb('shell','dumpsys','package',APP)):
            raise RuntimeError('App notification permission not granted after category action')
        print('Observed user-selected default category blocked, all other category states and app permission preserved',flush=True)

    def preferences(self):
        return channel_preferences(self.adb('shell','dumpsys','notification','--noredact'))

    def granted(self):
        return bool(re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=true',self.adb('shell','dumpsys','package',APP)))

    def zen(self):
        return self.adb('shell','settings','get','global','zen_mode').strip()

    def default_sound_node(self,before):
        settings='com.android.settings'
        self.default_category_switch()
        component=self.focused_component()
        if not component or not component.startswith(settings+'/'):
            raise RuntimeError('Focused default category not observed')
        def focused(): return self.focused_component()==component
        def enabled_sound():
            matches=self.candidates('Sound',package=settings)
            return matches[0] if len(matches)==1 and matches[0].get('enabled')=='true' and focused() else None
        try:
            sound=self.node('Sound',package=settings)
        except RuntimeError:
            # #39 actually reproduced the missing row on API33: it is below
            # the visible viewport. Only scroll the confirmed category's
            # unique native Settings recycler, never a generic scroll target.
            self.default_category_switch()
            if self.preferences()!=before or not focused(): raise RuntimeError('Sound category precondition changed')
            for attempt in range(1,4):
                nodes=[n for n in self.nodes() if n.get('package')==settings and self.bounds(n)]
                matches=[n for n in nodes if 'Sound' in self.label(n).splitlines()]
                views=[self.bounds(n) for n in nodes if n.get('resource-id')==settings+':id/recycler_view' and n.get('scrollable')=='true']
                if matches or len(views)!=1 or not focused(): raise RuntimeError('Sound absent/viewport identity not established')
                a,b,c,d=views[0]; x=str((a+c)//2)
                self.adb('shell','input','swipe',x,str(b+3*(d-b)//4),x,str(b+(d-b)//4),'400')
                try:
                    sound=wait_until(enabled_sound,'enabled unique Sound after bounded scroll',8)
                except RuntimeError:
                    continue
                print('Observed Sound after verified Settings viewport gesture',attempt,flush=True)
                break
            else:
                raise RuntimeError('Sound not revealed within three verified viewport gestures')
        if sound.get('enabled')!='true' or not focused() or self.preferences()!=before:
            raise RuntimeError('Enabled Sound on unchanged default category not observed')
        return sound

    def select_default_silence(self):
        before=self.preferences()
        zen=self.zen()
        if not self.granted() or zen!='0': raise RuntimeError('Expected permission and normal DND state')
        self.tap(self.default_sound_node(before))
        packages={'com.android.settings','com.android.providers.media','com.android.providers.media.module',
                  'com.android.soundpicker','com.google.android.soundpicker'}
        def selector():
            focused=self.focused_component()
            picker=focused.split('/',1)[0] if focused else None
            if picker not in packages: return None
            matches=self.candidates('None',package=picker)
            return (picker,matches[0]) if len(matches)==1 and matches[0].get('enabled')=='true' else None
        picker,none=wait_until(selector,'focused native sound selector, unique None')
        self.tap(none)
        self.click('OK',package=picker,seconds=15)
        after=wait_until(lambda: (prefs if sound_transition(before,prefs:=self.preferences()) else None),
                         'actual p3 sound selection without unrelated settings change')
        if not self.granted() or self.zen()!=zen: raise RuntimeError('Permission or DND changed')
        print('Actual isolated native choice changed default message channel sound to silence',flush=True)
        return after

    def check_dnd(self):
        if self.zen()!='0' or not self.granted(): raise RuntimeError('Normal DND and permission prerequisite missing')
        before=self.preferences()
        if before['ntf-message-3'][2]!='false': raise RuntimeError('Unexpected DND bypass')
        try:
            self.adb('shell','cmd','notification','set_dnd','none')
            wait_until(lambda:self.zen()=='2','actual total-silence DND enabled')
            event=self.real_notice(3,3)
            def intercepted():
                keys=[key for key in self.adb('shell','cmd','notification','list').splitlines()
                      if len(key.split('|'))>=4 and key.split('|')[1]==APP and event in key.split('|')[3]]
                if len(keys)!=1: return False
                report=self.adb('shell','dumpsys','notification','--noredact')
                return active_default_interception(report,keys[0]) is True
            wait_until(intercepted,'actual fresh message intercepted by OS DND')
            print('Observed OS DND interception (not physical audio)',flush=True)
        finally:
            self.adb('shell','cmd','notification','set_dnd','off')
            wait_until(lambda:self.zen()=='0','original DND restored')
            if self.preferences()!=before or not self.granted(): raise RuntimeError('DND changed channel or permission preferences')

    def copy_diagnostic_report(self,forbidden):
        def read_report():
            nodes=[n for n in self.private_nodes() if n.get('package')==APP]
            if any('Could not copy report' in self.label(n) for n in nodes):
                raise RuntimeError('UI reported diagnostic copy failure')
            values={value for n in nodes for field in ('text','content-desc')
                    if exact_report(value:=n.get(field,''),forbidden)}
            buttons=[n for n in nodes if self.label(n)=='Copy report' and self.bounds(n)
                     and n.get('clickable')=='true']
            if len(values)!=1 or len(buttons)!=1 or buttons[0].get('enabled')!='true':
                return None
            confirmed=any('Report copied' in self.label(n) for n in nodes)
            return next(iter(values)),buttons[0],confirmed
        _,button,_=wait_until(read_report,'full allowlisted report and unique enabled Copy report')
        self.tap(button)
        copied,_,confirmed=wait_until(read_report,'refreshed full copied report and enabled action')
        # The short Snackbar can expire before UIAutomator obtains an idle
        # snapshot. The mandatory proof is the complete actual clipboard paste
        # below; a visible explicit failure still fails immediately.
        print('Copy confirmation visible in refreshed snapshot:',confirmed,flush=True)
        digest=probe_action(self.adb,'paste')
        if not matches_report(copied,digest):
            raise RuntimeError('Native paste did not exactly match the refreshed allowlisted report')
        print('Observed complete native multiline clipboard paste and cleanup',flush=True)

    def check_denied_permission_ui(self):
        # The pinned upstream requests permission at every process start.
        # Test the settled, user-denied Android state, not a transient request
        # dialog. USER_FIXED represents a repeated denial; this is a real OS
        # permission fixture, not a production permission-setting change.
        permission='android.permission.POST_NOTIFICATIONS'
        def state():
            report=self.adb('shell','dumpsys','package',APP)
            rows=re.findall(r'(?m)^[ \t]*android\.permission\.POST_NOTIFICATIONS: granted=(true|false), flags=\[([^\]\n]*)\][ \t]*$',report)
            if len(rows)!=1: raise RuntimeError('Unique live notification permission state not observed')
            granted,flags=rows[0]
            return granted=='true',{flag.strip() for flag in flags.split('|') if flag.strip()}
        def require_denied():
            granted,flags=state()
            if granted or not {'USER_SET','USER_FIXED'}<=flags:
                print('Permission denial diagnostic:',{'granted':granted,'user_set':'USER_SET' in flags,'user_fixed':'USER_FIXED' in flags},flush=True)
                raise RuntimeError('Settled OS notification permission denial not observed')
        granted,initial_flags=state()
        if not granted: raise RuntimeError('Expected granted notification permission before denial')
        introduced=[flag for flag in ('user-set','user-fixed')
                    if flag.upper().replace('-','_') not in initial_flags]
        try:
            self.adb('shell','pm','revoke',APP,permission)
            self.adb('shell','pm','set-permission-flags',APP,permission,'user-set','user-fixed')
            require_denied()
            # Revocation can kill the app. Use the same clean restart path
            # already proved for the category-retention scenario.
            self.restart()
            require_denied()
            self.settings()
            self.contains('Android notifications disabled')
            old=self.test_keys()
            self.click('Test notification',clickable=True)
            self.contains('Allow pulse notifications in Android settings.')
            if self.test_keys()-old: raise RuntimeError('Denied permission generated a test notification')
            require_denied()
            print('Observed settled Android permission denial, UI feedback and no new test notification',flush=True)
        finally:
            if introduced:
                self.adb('shell','pm','clear-permission-flags',APP,permission,*introduced)
            self.adb('shell','pm','grant',APP,permission)
            restored,flags=state()
            if not restored: raise RuntimeError('Actual OS notification permission regrant not observed')
            user_flags={'USER_SET','USER_FIXED'}
            if flags&user_flags!=initial_flags&user_flags: raise RuntimeError('Initial notification permission flags not restored')

    def notification_status(self):
        self.settings()
        self.contains('Connected')
        if not self.granted(): raise RuntimeError('Notification permission not granted')
        if self.control('/stream-control',{'user':102,'pause':True})!={'ok':True}: raise RuntimeError('Stream pause failed')
        try:
            self.wait_state(lambda s:s['active']['102']==0,'selected managed account disconnected')
            wait_until(lambda: next((n for n in self.nodes() if n.get('package')==APP and any(label in self.label(n) for label in ('Connecting / retrying','Connection failed'))),None),'selected account non-connected state')
        finally:
            if self.control('/stream-control',{'user':102,'pause':False})!={'ok':True}: raise RuntimeError('Stream resume failed')
        self.wait_state(lambda s:s['active']['102']>=1,'selected managed account connected')
        self.contains('Connected')

    def local_test(self):
        before=self.control('/stats')
        initial=self.test_keys()
        self.click('Test notification',clickable=True)
        self.contains('Request sent to Android.')
        keys=wait_until(lambda:self.test_keys()-initial,'new local test notification')
        if len(keys)!=1: raise RuntimeError('Test notification not unique')
        self.shade('Test notification','Local display and sound test only; not a network delivery test.')
        match=re.search(r'test:[0-9a-f-]{36}',next(iter(keys)))
        if match is None: raise RuntimeError('Reserved test notification identity missing')
        self.notice_record(match[0],3)
        if self.pending_intent(self.adb('shell','dumpsys','notification','--noredact'),match[0])!='absent':
            raise RuntimeError('Test notice no-chat contentIntent not observed')
        after=self.control('/stats')
        if after['publishes']!=before['publishes'] or after['post_attempts']!=before['post_attempts']:
            raise RuntimeError('Local test made a bridge publish or enrollment request')

    def real_notice(self,kind,priority,expected=True):
        result=self.control('/publish',{'user':102,'kind':kind})
        if result['sent']!=1 or result['failed']!=0: raise RuntimeError('Actual bridge publication failed')
        event=result['event_id']
        def keys():
            return [k for k in self.adb('shell','cmd','notification','list').splitlines() if APP in k and event in k]
        if expected:
            wait_until(keys,'actual fresh message notification')
            self.notice_record(event,priority)
        else:
            for _ in range(10):
                if keys(): raise RuntimeError('Blocked channel displayed actual message notification')
                time.sleep(1)
        return event

    def notification_local_test(self):
        self.settings()
        self.local_test()
        self.real_notice(3,3)
        self.real_notice(1,2)
        states=self.category_states()
        if states[3]!=3 or states[2]!=2: raise RuntimeError('Default/low OS channel importance not observed')

    def notification_clipboard(self):
        try:
            probe_action(self.adb,'seed')
            self.adb('shell','am','start','-W','-n',self.activity)
            self.node('Inbox',bottom=True,seconds=90)
            self.notification_local_test()
            self.click('Test notification',clickable=True)
            self.contains('Request sent to Android.')
            audit=self.control('/audit')
            groups=[audit[k] for k in ('topics','endpoints','credentials','clicks','previews')]
            groups.append([a['login']['email'] for a in self.accounts])
            if any(not group or not all(isinstance(x,str) and x for x in group) for group in groups):
                raise RuntimeError('Diagnostic redaction canaries missing')
            self.click('Diagnostics',clickable=True)
            self.copy_diagnostic_report([x for group in groups for x in group])
        finally:
            probe_action(self.adb,'clear')

    def back_from_category(self):
        focused=wait_until(self.focused_component,'known foreground window after category change')
        if focused.startswith('com.android.settings/'): self.back()
        elif not focused.startswith(APP+'/'): raise RuntimeError('Unexpected foreground after category change')
        self.node('Default priority',clickable=True)
        self.back()
        self.node('Test notification',clickable=True)

    def notification_category(self):
        self.settings()
        self.real_notice(3,3)
        self.real_notice(1,2)
        self.check_dnd()
        self.click('Notification sound',clickable=True)
        for label in ('Minimum priority','Low priority','Default priority','High priority','Maximum priority'):
            self.node(label)
        self.click('Default priority',clickable=True)
        silent=self.select_default_silence()
        self.back_from_category()
        self.local_test()
        self.real_notice(3,3)
        self.real_notice(1,2)
        self.restart()
        self.settings()
        if self.preferences()!=silent or not self.granted() or self.zen()!='0':
            raise RuntimeError('User sound preference not retained after restart')
        self.click('Notification sound',clickable=True)
        self.click('Default priority',clickable=True)
        original=self.category_states()
        self.disable_default_category(original)
        self.back_from_category()
        old=self.test_keys()
        self.click('Test notification',clickable=True)
        self.contains('Enable the default pulse message category in Android settings.')
        if self.test_keys()-old: raise RuntimeError('Blocked category generated a new test notification')
        blocked=self.real_notice(3,3,expected=False)
        self.real_notice(1,2)
        if any(APP in key and blocked in key for key in self.adb('shell','cmd','notification','list').splitlines()):
            raise RuntimeError('Blocked message resurfaced after unrelated priority delivery')
        self.restart()
        self.settings()
        if self.category_states()!={**original,3:0}: raise RuntimeError('Category choice not retained after restart')
        final=self.preferences()
        if any(final.get(k)!=v for k,v in silent.items() if k!='ntf-message-3') or set(final)!=set(silent) or final['ntf-message-3'][0] not in ('null',"'null'") or final['ntf-message-3'][1:3]!=(0,'false') or self.zen()!='0' or not self.granted():
            raise RuntimeError('Unrelated OS preference changed after block')
        self.click('Test notification',clickable=True)
        self.contains('Enable the default pulse message category in Android settings.')

    def notification_denied_permission(self):
        self.check_denied_permission_ui()
