"""Opt-in Stage B fixture contract, not production priority classification.

Options feed the pinned real bridge poller; expected_priority is only an
assertion for its output. The original managed fixture remains unchanged.
"""

CASES = {
    'first-low': (21, 42, 'qa-channel', 2, 0, None, 2),
    'second-low': (22, 43, 'qa-projects', 2, 0, None, 2),
    'fallback-low': (23, 44, 'qa-unconfigured', 2, 0, None, 2),
    'first-high': (24, 42, 'qa-channel', 4, 8, None, 2),
    'second-max': (25, 43, 'qa-projects', 5, 0, 'qa-max', 2),
    'fallback-min': (26, 44, 'qa-unconfigured', 1, 0, None, 1),
    'fallback-default': (27, 44, 'qa-unconfigured', 3, 16, None, 2),
    'fallback-high': (28, 44, 'qa-unconfigured', 4, 8, None, 2),
    'fallback-max': (29, 44, 'qa-unconfigured', 5, 0, 'qa-max', 2),
    # Nine additional real synthetic channel anchors for the installation
    # cap case only. The first three ordinary routing fixtures remain intact.
    **{f'cap-{channel}': (channel-15, channel, f'qa-zz-{channel}', 2, 0, None, 2)
       for channel in range(45,54)},
    'access-renamed': (39,45,'qa-zz-45',2,0,None,2),
}
REALMS = {101: 'https://127.0.0.1:18765', 102: 'https://127.0.0.1:18768'}


def personal_candidate(account, uid, case):
    """Reject wrong account, non-opt-in data, and nonunique wire targets."""
    if (type(uid) is not int or uid not in REALMS or not isinstance(case, str)
            or case not in CASES or account.get('personal_sounds') is not True
            or account.get('login', {}).get('user_id') != uid
            or account.get('realm') != REALMS[uid]):
        return None
    offset, channel, name, priority, flags, folder, default = CASES[case]
    if uid==102 and channel==45:
        from personal_sound_access_fixture import RENAMED
        streams=[row for row in account.get('register',{}).get('streams',[]) if row.get('stream_id')==45]
        if len(streams)==1 and streams[0].get('name')==RENAMED:
            name=RENAMED
    for key in ('streams', 'subscriptions'):
        rows = [row for row in account.get('register', {}).get(key, [])
                if row.get('stream_id') == channel]
        if len(rows) != 1 or rows[0].get('name') != name:
            return None
    matches = [row for row in account.get('messages', []) if row.get('id') == uid*100+offset]
    if len(matches) != 1:
        return None
    message = matches[0]
    if (message.get('stream_id') != channel or message.get('display_recipient') != name
            or message.get('subject') != 'qa-sounds' or message.get('type') != 'stream'
            or message.get('sender_id') != 103):
        return None
    return message, {'expected_priority': priority, 'user_message_flags': flags,
                     'folder_name': folder, 'default_priority': default}


def personal_test_payload(account,uid):
    """Pinned bridge enrollment wire shape, not an actual enrollment request."""
    if (type(uid) is not int or uid not in REALMS or account.get('personal_sounds') is not True
            or account.get('login',{}).get('user_id')!=uid or account.get('realm')!=REALMS[uid]):
        return None
    return dict(title='Zulip push · test',
                message='Тестовое уведомление ntfy4zulip. Если вы его видите, подписка работает.',
                priority=3,tags=('white_check_mark','bell'),source='enrollment',user_id=uid)
