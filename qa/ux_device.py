"""PRODUCT-02 black-box Android UI actions, on the one disposable signed APK."""
import re
import time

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
    lines=value.strip().splitlines()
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


def channel_importance(report,channel):
    values=set(re.findall(r"NotificationChannel\{mId='"+re.escape(channel)+r"'[^\n]*?mImportance=(\d+)",report))
    return int(values.pop()) if len(values)==1 else None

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

    def node(self,text,*,package=APP,clickable=False,bottom=False,seconds=45):
        def read():
            nodes=self.candidates(text,package=package,clickable=clickable)
            if bottom and nodes:
                bottom_y=max(self.bounds(n)[1] for n in nodes)
                lowest=[n for n in nodes if self.bounds(n)[1]==bottom_y]
                return lowest[0] if len(lowest)==1 else None
            return nodes[0] if len(nodes)==1 else None
        return wait_until(read,text,seconds)

    def click(self,text,**kwargs):
        self.tap(self.node(text,**kwargs))

    def contains(self,text,seconds=45):
        return wait_until(lambda:next((n for n in self.nodes() if n.get('package')==APP
            and text in self.label(n) and self.bounds(n)),None),text,seconds)

    def back(self):
        self.adb('shell','input','keyevent','KEYCODE_BACK')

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
        self.adb('shell','am','start','-W','-n',self.activity)
        self.node('Inbox',bottom=True,seconds=90)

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

    def paste_report(self,copied,forbidden):
        # Use the same user-visible Flutter selection toolbar as a finger tap,
        # not KEYCODE_PASTE (unsupported by the pinned editing shortcuts).
        # The single-line search input deletes LF, rather than replacing it
        # with spaces; compare all remaining characters, not partial matches.
        expected=copied.replace('\n','')
        if not expected or any(secret and secret in expected for secret in forbidden):
            raise RuntimeError('Unsafe local report paste expected value')
        self.tap(self.input_field('Find channels and topics',expected_value=''))
        a,b,c,d=self.bounds(self.input_field('Find channels and topics',focused=True))
        x,y=str((a+c)//2),str((b+d)//2)
        self.adb('shell','input','swipe',x,y,x,y,'750')
        self.click('Paste',clickable=True)
        self.input_field('Find channels and topics',expected_value=expected)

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
        self.contains('QA channel 102')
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
        self.contains('Pinned messages (1)')
        self.restart()
        self.open_topic()
        self.contains('Pinned messages (1)')
        self.back()
        self.switch(101)
        self.open_topic(101)
        self.expect_action('QA channel 101','Pin message')
        self.back()
        self.switch(102)
        self.open_topic()
        self.contains('Pinned messages (1)')
        self.click('Pinned messages (1)')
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
        self.contains('Pinned messages (1)')
        self.forward_picker()
        self.click('Channels',clickable=True)
        self.click('qa-channel')
        self.contains('Choose topic')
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

    def notifications(self):
        self.settings()
        self.contains('Connected')
        before=self.control('/stats')
        if self.control('/stream-control',{'user':102,'pause':True})!={'ok':True}: raise RuntimeError('Stream pause failed')
        try:
            self.wait_state(lambda s:s['active']['102']==0,'selected managed account disconnected')
            wait_until(lambda: next((n for n in self.nodes() if n.get('package')==APP and any(label in self.label(n) for label in ('Connecting / retrying','Connection failed'))),None),'selected account non-connected state')
        finally:
            if self.control('/stream-control',{'user':102,'pause':False})!={'ok':True}: raise RuntimeError('Stream resume failed')
        self.wait_state(lambda s:s['active']['102']>=1,'selected managed account connected')
        self.contains('Connected')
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
        # Actual bridge events prove that local test uses the same default
        # channel and establish nonempty redaction canaries.
        def real_notice(kind,priority,expected=True):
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
        real_notice(3,3)
        real_notice(1,2)
        def importance(priority):
            return channel_importance(self.adb('shell','dumpsys','notification','--noredact'),f'ntf-message-{priority}')
        if importance(3)!=3 or importance(2)!=2: raise RuntimeError('Default/low OS channel importance not observed')
        # Opening SystemUI may reset the route-local last-test state.
        # Submit again on the current foreground route immediately before
        # reading the report, rather than expecting an obsolete session value.
        self.click('Test notification',clickable=True)
        self.contains('Request sent to Android.')
        self.click('Diagnostics',clickable=True)
        audit=self.control('/audit')
        forbidden=[*audit['topics'],*audit['endpoints'],*audit['credentials'],*audit['clicks'],
                   *audit['previews'],*[a['login']['email'] for a in self.accounts]]
        if not audit['clicks'] or not audit['previews']: raise RuntimeError('Diagnostic redaction canaries missing')
        def read_report():
            values=set()
            for node in self.nodes():
                if node.get('package')!=APP: continue
                for field in ('text','content-desc'):
                    value=node.get(field,'')
                    if exact_report(value,forbidden): values.add(value.strip())
            return next(iter(values)) if len(values)==1 else None
        wait_until(read_report,'full allowlisted diagnostic report')
        self.click('Copy report',clickable=True)
        self.contains('Report copied')
        copied=wait_until(read_report,'refreshed full copied report')
        self.back(); self.back()
        # Paste only into the local name search; never send a report.
        self.open_channels()
        self.paste_report(copied,forbidden)
        print('Observed complete projected clipboard report in local search',flush=True)
        self.click('Clear',clickable=True)
        self.input_field('Find channels and topics',expected_value='')
        self.hide_keyboard()
        self.settings()
        self.click('Notification sound',clickable=True)
        for label in ('Minimum priority','Low priority','Default priority','High priority','Maximum priority'):
            self.node(label)
        self.click('Default priority')
        self.node('ntfy messages (default priority)',package='com.android.settings',seconds=45)
        def switch_node():
            nodes=[n for n in self.nodes() if n.get('package')=='com.android.settings' and self.bounds(n)]
            labels={'allow notifications','show notifications','all ntfy messages (default priority) notifications'}
            def marked(node):
                return self.label(node).casefold() in labels
            matches=set()
            for node in nodes:
                if not any(marked(c) for c in node.iter('node')): continue
                choices=[c for c in node.iter('node') if c.get('checkable')=='true'
                         and c.get('checked')=='true' and self.bounds(c)]
                if len(choices)==1: matches.add(choices[0])
            return next(iter(matches)) if len(matches)==1 else None
        self.tap(wait_until(switch_node,'enabled default category notification switch'))
        wait_until(lambda:importance(3)==0 and importance(2)==2,'specific default OS category disabled; low preserved')
        self.back(); self.back()
        old=self.test_keys()
        self.click('Test notification',clickable=True)
        self.contains('Enable the default pulse message category in Android settings.')
        if self.test_keys()-old: raise RuntimeError('Blocked category generated a new test notification')
        blocked=real_notice(3,3,expected=False)
        real_notice(1,2)
        if any(APP in key and blocked in key for key in self.adb('shell','cmd','notification','list').splitlines()):
            raise RuntimeError('Blocked message resurfaced after unrelated priority delivery')
        self.restart()
        self.settings()
        if importance(3)!=0 or importance(2)!=2: raise RuntimeError('Category choice not retained after restart')
        self.click('Test notification',clickable=True)
        self.contains('Enable the default pulse message category in Android settings.')
        # Android permission is separate from the category, observe denial in UI.
        self.adb('shell','pm','revoke',APP,'android.permission.POST_NOTIFICATIONS')
        try:
            if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',self.adb('shell','dumpsys','package',APP)):
                raise RuntimeError('Actual OS permission denial not observed')
            self.adb('shell','am','start','-W','-n',self.activity)
            self.node('Inbox',bottom=True,seconds=90)
            self.settings()
            self.contains('Android notifications disabled')
            old=self.test_keys()
            self.click('Test notification',clickable=True)
            self.contains('Allow pulse notifications in Android settings.')
            if self.test_keys()-old: raise RuntimeError('Denied permission generated a test notification')
        finally:
            self.adb('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        print('NTF-UX-01 state, 02 actual local notice and blocked category, 03 safe report/copy, 04 Android category launch PASS',flush=True)
