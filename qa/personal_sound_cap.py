"""Installation-wide cap: real rule UI, exact OS state, all retained routes.

No shell writes of app rules/categories/tones. The fixture has 12 channels
per enrolled lifetime. Create eleven on 101 and nine on 102, then attempt
the 21st on 102. An incorrect per-account cap cannot pass this split.
"""
from personal_sound_routing import (APP, SETTINGS, CAP_SUITE, _focus, _scroll_action,
    add_rule, category_added, local_effects_unchanged, open_rules, return_rule, start_personal_case)
from personal_sound_lifetime import exit_home

CAP_CHANNELS=((42,'qa-channel','first-low'),(43,'qa-projects','second-low'),
              *((ch,f'qa-zz-{ch}',f'cap-{ch}') for ch in range(45,54)))
CHANNELS_BY_ACCOUNT={101:CAP_CHANNELS,102:CAP_CHANNELS[:9]}
REFUSED=CAP_CHANNELS[9]
LIMIT_MESSAGE='Limit: 20 rules per installation. Remove an existing rule in any account.'
MAX_SWIPES=20  # at most eleven rendered rules in a single account's list


def reveal_limit_status(ux,wait_until):
    """The refusal message is above the long rule list, not beside Add."""
    for attempt in range(MAX_SWIPES+1):
        if not _focus(ux,APP) or not ux.candidates('Individual sounds',package=APP):
            raise RuntimeError('Expected personal rule page after cap refusal')
        status=ux.candidates(LIMIT_MESSAGE,package=APP)
        if len(status)==1:return
        if status:raise RuntimeError('Ambiguous cap refusal status')
        if any('System restrictions and blocks on the original priority still apply.' in ux.label(n)
               for n in ux.nodes() if n.get('package')==APP and ux.bounds(n)):
            wait_until(lambda:len(ux.candidates(LIMIT_MESSAGE,package=APP))==1
                       if _focus(ux,APP) and ux.candidates('Individual sounds',package=APP) else False,
                       'actual installation-wide cap refusal')
            return
        if attempt==MAX_SWIPES:break
        views=[ux.bounds(n) for n in ux.nodes() if n.get('package')==APP
               and n.get('scrollable')=='true' and ux.bounds(n)]
        if len(views)!=1:raise RuntimeError('Unique personal rule list not observed')
        a,b,c,d=views[0]
        ux.adb('shell','input','swipe',str((a+c)//2),str(b+(d-b)//4),
               str((a+c)//2),str(b+3*(d-b)//4),'400')
        wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds',package=APP),
                   'same personal rule page after swipe',8)
    raise RuntimeError('Installation-wide cap status not observed')


def cap_case(ux,wait_until):
    owners,deliver,prefs=start_personal_case(ux,wait_until)
    routes={}
    def unchanged():
        if ux.preferences()!=prefs or not ux.granted() or ux.zen()!='0':
            raise RuntimeError('Cap case changed exact OS settings or permission/DND')
    for uid in (101,102):
        if uid==102:exit_home(ux,wait_until)
        open_rules(ux,wait_until,uid=uid)
        ux.node('No individual rules configured')
        for channel,name,_ in CHANNELS_BY_ACCOUNT[uid]:
            unchanged()
            before=prefs
            category,prefs=add_rule(ux,wait_until,owners[uid],channel,name,max_swipes=MAX_SWIPES)
            if category_added(before,prefs,owners[uid],channel)!=category:
                raise RuntimeError('Cap creation altered a peer or wrong category')
            wait_until(lambda:_focus(ux,SETTINGS) and ux.candidates('Individual sound '+category[-12:],package=SETTINGS),
                       'exact new personal category settings')
            ux.back()
            wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds'),
                       'return to personal rules after cap addition')
            # Latest channel has the greatest configured ID and is above Add.
            _scroll_action(ux,'Add',APP,'Individual sounds',wait_until,max_swipes=MAX_SWIPES)
            return_rule(ux,wait_until,category,prefs)
            routes[(owners[uid],channel)]=category
    unchanged()
    if len(routes)!=20 or len(set(routes.values()))!=20:
        raise RuntimeError('Twenty distinct exact personal categories not proven')
    ux.tap(_scroll_action(ux,'Add',APP,'Individual sounds',wait_until,max_swipes=MAX_SWIPES))
    ux.node('Choose channel')
    ux.click(REFUSED[1],clickable=True)
    ux.contains('Create a separate Android category with its own sound and importance')
    unchanged()
    counters=ux.control('/stats')
    keys=set(ux.adb('shell','cmd','notification','list').splitlines())
    ux.click('Configure in Android',clickable=True)
    wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds'),
               'return to rules without opening native settings after cap refusal')
    reveal_limit_status(ux,wait_until)
    unchanged()
    if (not local_effects_unchanged(counters,ux.control('/stats'))
            or set(ux.adb('shell','cmd','notification','list').splitlines())-keys):
        raise RuntimeError('Refused rule caused an unexpected side effect')
    # Test every retained active rule with a fresh actual bridge message. OS
    # categories alone could survive an evicted rule and cannot prove the cap.
    for uid in (101,102):
        for _,_,case in CHANNELS_BY_ACCOUNT[uid]:
            deliver(uid,case,routes)
            unchanged()
    deliver(102,REFUSED[2],routes)
    unchanged()
    for uid in (102,101):
        deliver(uid,'fallback-low',routes)
        unchanged()
    print('Actual global 20-rule cap, 21st refused, all twenty retained routes and both ordinary fallback controls observed',flush=True)
