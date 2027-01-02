"""One disposable private channel's authenticated Zulip lifecycle; never app state."""
import copy

MODES=('rename','revoke','restore','delete','delete-picker')
ORIGINAL='qa-zz-45'
RENAMED='qa-renamed-45'
EMPTY_GROUP={'direct_members':[],'direct_subgroups':[]}


def opted_in(account,uid):
    return (type(uid) is int and uid==102 and account.get('personal_sounds') is True
            and account.get('login',{}).get('user_id')==uid
            and account.get('realm')=='https://127.0.0.1:18768')


def access_denied(account,channel):
    # Scoped to this opted-in fixture. Do not change legacy history semantics.
    return (opted_in(account,102) and channel in (45,46)
            and not any(s.get('stream_id')==channel for s in account['register']['subscriptions']))


def change_access(account,uid,mode,saved):
    """Validate before modifying a copy; caller commits one ordered event atomically."""
    if not opted_in(account,uid) or mode not in MODES:
        raise ValueError('Unadmitted synthetic access mutation')
    next_account=copy.deepcopy(account)
    register=next_account['register']
    channel=46 if mode=='delete-picker' else 45
    expected=ORIGINAL if mode=='rename' else 'qa-zz-46' if channel==46 else RENAMED
    streams=[s for s in register['streams'] if s.get('stream_id')==channel]
    subs=[s for s in register['subscriptions'] if s.get('stream_id')==channel]
    if (len(streams)!=1 or len(subs)!=(0 if mode=='restore' else 1)
            or any(r.get('name')!=expected for r in streams+subs)):
        raise ValueError('Unexpected exact channel/subscription scope')
    if channel==45 and any(r.get('invite_only') is not True or r.get('is_web_public') is not False
        or r.get('history_public_to_subscribers') is not False
        or any(r.get(key)!=EMPTY_GROUP for key in ('can_add_subscribers_group','can_subscribe_group'))
        for r in streams+subs+([saved] if mode=='restore' and isinstance(saved,dict) else [])):
        raise ValueError('Private access prerequisites missing')
    previous=register['last_event_id']
    if type(previous) is not int:
        raise ValueError('Bad synthetic event cursor')
    event={'id':previous+1}
    if mode=='rename':
        for row in streams+subs: row['name']=RENAMED
        for message in next_account['messages']:
            if message.get('stream_id')==channel:message['display_recipient']=RENAMED
        event.update(type='stream',op='update',stream_id=channel,name=ORIGINAL,property='name',value=RENAMED)
    elif mode=='revoke':
        if saved is not None:raise ValueError('Unexpected already saved subscription')
        saved=copy.deepcopy(subs[0])
        register['subscriptions'].remove(subs[0])
        event.update(type='subscription',op='remove',subscriptions=[{'stream_id':channel,'name':RENAMED}])
    elif mode=='restore':
        if not isinstance(saved,dict) or saved.get('stream_id')!=channel or saved.get('name')!=RENAMED:
            raise ValueError('Exact prior subscription missing')
        register['subscriptions'].append(copy.deepcopy(saved))
        event.update(type='subscription',op='add',subscriptions=[copy.deepcopy(saved)])
        saved=None
    else:
        register['streams'].remove(streams[0])
        register['subscriptions'].remove(subs[0])
        event.update(type='stream',op='delete',stream_ids=[channel])
    register['last_event_id']=event['id']
    return next_account,event,saved
