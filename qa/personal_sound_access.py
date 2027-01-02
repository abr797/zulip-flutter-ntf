"""Actual signed-candidate access lifecycle through authenticated Zulip events.

No app database or Android category writes. Late delivery is a real bridge
publication while the receiver is paused, before fixture access is removed.
"""
from contextlib import contextmanager

from personal_sound_routing import (APP, SETTINGS, _focus, _scroll_action, add_rule,
    local_effects_unchanged, open_rules, publish_personal, return_rule, select_tone, start_personal_case)
from personal_sound_access_fixture import ORIGINAL, RENAMED
from personal_sound_blocks import absent, guard_state
from personal_sound_lifetime import exit_home
from personal_sound_recovery import force_stopped, observe_route, reconnect, reopen


def access_receipt(before,after,receipt,mode,channel):
    """Exactly one target-account fixture event, no peer or enrollment mutation."""
    eid=before['catalog_last']['102']+1
    return (set(receipt)=={'user','mode','stream_id','event_id'}
            and all(type(receipt[k]) is int for k in ('user','stream_id','event_id'))
            and receipt==dict(user=102,mode=mode,stream_id=channel,event_id=eid)
            and after['catalog_event_count']=={**before['catalog_event_count'],
                '102':before['catalog_event_count']['102']+1}
            and after['catalog_last']=={**before['catalog_last'],'102':eid}
            and after['catalog_ack']['101']==before['catalog_ack']['101']
            and before['catalog_ack']['102']==eid-1
            and before['catalog_ack']['102']<=after['catalog_ack']['102']<=eid
            and all(after[k]==before[k] for k in ('logins','posts','post_attempts','publishes','registers')))


def access_ack(before,after,receipt,mode,channel):
    return access_receipt(before,after,receipt,mode,channel) and after['catalog_ack']['102']==receipt['event_id']


def mutate(ux,mode,channel):
    before=ux.control('/stats')
    receipt=ux.control('/personal-access',{'user':102,'mode':mode})
    if not access_receipt(before,ux.control('/stats'),receipt,mode,channel):
        raise RuntimeError('Exact authenticated target-only access mutation not observed')
    ux.wait_state(lambda s:access_ack(before,s,receipt,mode,channel),
                  'device acknowledged exact authenticated access event',90)


def picker(ux,wait_until,name,*,available):
    ux.tap(_scroll_action(ux,'Add',APP,'Individual sounds',wait_until))
    ux.node('Choose channel')
    # Search within this exact page's sole input, not a notification title.
    ux.tap(ux.input_field())
    ux.adb('shell','input','text',name)
    ux.hide_keyboard()
    def exact_query():
        return (_focus(ux,APP) and ux.candidates('Choose channel') and
                ux.input_field().get('text')==name)
    wait_until(exact_query,'exact local channel search value')
    def results():
        return [n for n in ux.candidates(name,clickable=True) if n.get('class')!='android.widget.EditText']
    if available:
        def unique_result():
            matches=results()
            return matches[0] if _focus(ux,APP) and len(matches)==1 and matches[0].get('enabled')=='true' else None
        ux.tap(wait_until(unique_result,'unique enabled channel search result'))
        ux.contains('Create a separate Android category with its own sound and importance')
    else:
        ux.node('No available channels')
        if results():
            raise RuntimeError('Inaccessible channel still selectable')
        ux.back()
        ux.node('No individual rules configured')


def empty_rule(ux,wait_until,prefs,category):
    ux.node('No individual rules configured')
    _scroll_action(ux,'Add',APP,'Individual sounds',wait_until)
    if ux.candidates('Category available · '+category[-12:]) or ux.candidates('Use ordinary sound',clickable=True):
        raise RuntimeError('Old rule still visible despite empty-rule state')
    guard_state(ux,prefs)


@contextmanager
def paused_late(ux,wait_until,owner,prefs,seen,case,cursor):
    before=ux.control('/stats')
    try:
        if ux.control('/stream-control',{'user':102,'pause':True})!={'ok':True}:
            raise RuntimeError('Could not pause exact target receiver')
        ux.wait_state(lambda s:s['active']['102']==0 and s['active']['101']>=1,
                      'only target receiver paused',60)
        _,late=publish_personal(ux,102,case,seen)
        if ux.control('/stats')['active']['102']!=0:raise RuntimeError('Target receiver resumed too early')
        absent(ux,late,owner)
        yield late
        absent(ux,late,owner)
        if ux.control('/stats')['active']['102']!=0:raise RuntimeError('Target receiver was not paused')
    finally:
        if ux.control('/stream-control',{'user':102,'pause':False})!={'ok':True}:
            raise RuntimeError('Target receiver pause not restored')
    ux.wait_state(lambda s:reconnect(before,s,{102:cursor}),
                  'actual reconnect on preceding exact event cursor',120)
    observe_route(ux,wait_until,late,owner,'ntf-message-2',2)
    guard_state(ux,prefs)


def access_case(ux,wait_until,observe_notice):
    owners,deliver,_=start_personal_case(ux,wait_until)
    routes={}
    chosen=set()
    for uid in (101,102):
        if uid==102:exit_home(ux,wait_until)
        open_rules(ux,wait_until,uid=uid)
        ux.node('No individual rules configured')
        cat,prefs=add_rule(ux,wait_until,owners[uid],45,ORIGINAL)
        prefs,label=select_tone(ux,cat,prefs,chosen,wait_until)
        chosen.add(label)
        routes[(owners[uid],45)]=cat
        return_rule(ux,wait_until,cat,prefs)
    target=routes[(owners[102],45)]
    seen=set()
    def send(uid,case):
        _,event=deliver(uid,case,routes)
        if event in seen:raise RuntimeError('Repeated access control event')
        seen.add(event)
        guard_state(ux,prefs)
        return event
    send(102,'cap-45')
    send(101,'cap-45')
    mutate(ux,'rename',45)
    ux.node(RENAMED)
    ux.node('Category available · '+target[-12:])
    if ux.candidates(ORIGINAL):raise RuntimeError('Old channel name still displayed')
    event=send(102,'access-renamed')
    observe_notice('QA personal 102 access-renamed',event,'Zulip · #qa-renamed-45 · qa-sounds')
    send(101,'cap-45')

    def invalidate(mode):
        # A fresh accepted cursor immediately precedes the queued publication.
        cursor=send(102,'cap-45')
        with paused_late(ux,wait_until,owners[102],prefs,seen,'cap-45',cursor):
            mutate(ux,mode,45)
            # Known access loss/deletion must remove the binding before late
            # delivery. A retained OS tone/category alone is not an active rule.
            empty_rule(ux,wait_until,prefs,target)
            picker(ux,wait_until,RENAMED,available=False)
            guard_state(ux,prefs)
            routes.pop((owners[102],45))
        send(102,'fallback-low')
        send(101,'cap-45')
        empty_rule(ux,wait_until,prefs,target)

    invalidate('revoke')
    mutate(ux,'restore',45)
    empty_rule(ux,wait_until,prefs,target)
    cursors={102:send(102,'cap-45'),101:send(101,'cap-45')}
    before=ux.control('/stats')
    force_stopped(ux)
    reopen(ux)
    ux.wait_state(lambda s:reconnect(before,s,cursors),'both fresh receivers with exact saved cursors',120)
    send(102,'cap-45')
    send(101,'cap-45')
    open_rules(ux,wait_until)
    empty_rule(ux,wait_until,prefs,target)
    # Access regain must not auto-reactivate. Explicit re-enable must reuse
    # the exact existing category with the previously chosen tone.
    picker(ux,wait_until,RENAMED,available=True)
    guard_state(ux,prefs)
    ux.click('Configure in Android',clickable=True)
    wait_until(lambda:_focus(ux,SETTINGS) and ux.candidates('Individual sound '+target[-12:],package=SETTINGS),
               'same exact target category after explicit re-enable')
    return_rule(ux,wait_until,target,prefs)
    routes[(owners[102],45)]=target
    send(102,'cap-45')
    invalidate('delete')

    # A separate unconfigured channel is deleted while its genuine confirmation
    # is still visible. Confirming the stale selection cannot create a rule/category.
    cursor=send(102,'fallback-low')
    picker(ux,wait_until,'qa-zz-46',available=True)
    guard_state(ux,prefs)
    with paused_late(ux,wait_until,owners[102],prefs,seen,'cap-46',cursor):
        mutate(ux,'delete-picker',46)
        ux.node('qa-zz-46')
        counters=ux.control('/stats')
        keys=set(ux.adb('shell','cmd','notification','list').splitlines())
        ux.click('Configure in Android',clickable=True)
        wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds'),
                   'stale confirmation returns to app without Settings')
        empty_rule(ux,wait_until,prefs,target)
        if (not local_effects_unchanged(counters,ux.control('/stats'))
                or set(ux.adb('shell','cmd','notification','list').splitlines())-keys):
            raise RuntimeError('Stale confirmation caused unexpected side effect')
        picker(ux,wait_until,'qa-zz-46',available=False)
    send(102,'fallback-low')
    send(101,'cap-45')
    empty_rule(ux,wait_until,prefs,target)
    print('Actual rename, lost/restored access, late ordinary delivery, restart, explicit reuse, deletion and stale confirmation; peer retained',flush=True)
