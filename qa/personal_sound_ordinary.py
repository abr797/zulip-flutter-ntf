"""Verify actual EN/RU ordinary settings and unchanged native category IDs.

Source strings are pinned NTF-UX-05 §4.1 and upstream RU navigation at
92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1. The Android 13 LocaleManager shell
set/get-app-locales syntax is pinned AOSP android-13.0.0_r1.
"""
import re
from personal_sound_routing import APP, SETTINGS, _focus, _scroll_action, start_personal_case
from personal_sound_blocks import guard_state

LABELS={
    'en':('Notification sound',
          'Examples follow the default ntfy4zulip configuration. The server administrator can change message-type priorities; a channel folder can raise priority. Android controls sound and importance for the entire app. Priorities 1 and 2 are silent by default.',
          ('Minimum priority','Low priority','Default priority','High priority','Maximum priority'),
          ('No message types by default; assigned explicitly by the server.',
           'Ordinary channel messages.',
           '@all / @everyone mentions, group direct messages, test notifications.',
           '@user / @group mentions and one-to-one direct messages.',
           'Messages assigned priority 5 by the server, for example from a maximum-priority folder.')),
    'ru':('Звук уведомлений',
          'Примеры соответствуют стандартным настройкам ntfy4zulip. Администратор сервера может изменить приоритеты типов сообщений; папка канала может повысить приоритет. Звук и важность задаются в Android для всего приложения. По умолчанию приоритеты 1 и 2 беззвучны.',
          ('Минимальный приоритет','Низкий приоритет','Обычный приоритет','Высокий приоритет','Максимальный приоритет'),
          ('Нет типов сообщений по умолчанию; назначается сервером явно.',
           'Обычные сообщения в каналах.',
           'Упоминания всех (@all / @everyone), групповые личные чаты, тестовые уведомления.',
           'Адресные упоминания (@user / @group) и личные чаты один на один.',
           'Сообщения, которым сервер назначил приоритет 5, например из папки с максимальным приоритетом.')),
}


def ordinary_labels(lang):
    page,note,labels,descriptions=LABELS[lang]
    return page,note,tuple((title,f'{i} — {desc}') for i,(title,desc) in enumerate(zip(labels,descriptions),1))


def locale_tags(report):
    match=re.fullmatch(r'Locales for '+re.escape(APP)+r' for user 0 are \[([a-zA-Z0-9,-]*)\]',report.strip())
    if not match: raise RuntimeError('Exact application locale readback not observed')
    return match[1]


def category_title(priority):
    if type(priority) is not int or priority not in range(1,6): raise ValueError('Invalid priority')
    return 'ntfy messages ('+('minimum','low','default','high','maximum')[priority-1]+' priority)'


def ordinary_row(ux, title, description):
    """Same unique actionable semantic row, in one fresh UI snapshot."""
    nodes=ux.nodes()
    titles={t for lang in LABELS for t,_ in ordinary_labels(lang)[2]}
    descriptions={d for lang in LABELS for _,d in ordinary_labels(lang)[2]}
    matches=[]
    for row in nodes:
        outer=ux.bounds(row)
        if (row.get('package')!=APP or row.get('clickable')!='true'
                or row.get('enabled')!='true' or not outer):
            continue
        labels=set()
        for node in row.iter('node'):
            inner=ux.bounds(node)
            if (node.get('package')==APP and inner and
                    outer[0]<=inner[0]<inner[2]<=outer[2] and outer[1]<=inner[1]<inner[3]<=outer[3]):
                labels.update(ux.label(node).splitlines())
        if title in labels:
            matches.append((row,labels&titles=={title} and labels&descriptions=={description}))
    return matches[0][0] if len(matches)==1 and matches[0][1] else None


def ordinary_ids(prefs):
    """Each unique ordinary live OS identity must have its exact native name."""
    for priority in range(1,6):
        category=f'ntf-message-{priority}'
        name=category_title(priority)
        matches=[key for key, row in prefs.items()
                 if re.findall(r'\bmName=([^,}]+)',row[3])==[name]]
        if matches!=[category] or re.findall(r'\bmDeleted=([^,}]+)',prefs[category][3])!=['false']:
            raise RuntimeError('Exact pre-existing ordinary category identity not observed')


def set_locale(ux,lang):
    cmd=['shell','cmd','locale','set-app-locales',APP,'--user','0']
    if lang: cmd.extend(('--locales',lang))
    ux.adb(*cmd)
    if locale_tags(ux.adb('shell','cmd','locale','get-app-locales',APP,'--user','0'))!=lang:
        raise RuntimeError('Application locale change/restore not observed')


def ordinary_case(ux,wait_until,lang):
    _,deliver,initial=start_personal_case(ux,wait_until)
    # Materialize all ordinary categories in native EN and make a real user
    # preference before checking the new localization, not a shell write.
    ux.switch(102)
    ux.settings()
    ux.click('Notification sound',clickable=True)
    ux.tap(_scroll_action(ux,'Default priority',APP,'Notification sound',wait_until))
    silent=ux.select_default_silence()
    if set(silent)!=set(initial) or any(initial[k]!=silent[k] for k in initial if k!='ntf-message-3'):
        raise RuntimeError('Pre-existing ordinary settings changed unexpectedly')
    ordinary_ids(silent)
    original=locale_tags(ux.adb('shell','cmd','locale','get-app-locales',APP,'--user','0'))
    # Fresh disposable install must not carry a previous case locale.
    if original!='': raise RuntimeError('Unexpected pre-existing application locale')
    try:
        set_locale(ux,'ru-RU' if lang=='ru' else 'en-US')
        ux.adb('shell','am','force-stop',APP)
        ux.adb('shell','am','start','-W','-n',ux.activity)
        inbox,menu,settings=('Входящие','Меню','Настройки') if lang=='ru' else ('Inbox','Menu','Settings')
        ux.node(inbox,bottom=True,seconds=90)
        ux.click(menu,clickable=True)
        ux.click(settings,clickable=True)
        page,note,rows=ordinary_labels(lang)
        ux.click(page,clickable=True)
        ux.contains(note)
        guard_state(ux,silent)
        for priority,(title,desc) in enumerate(rows,1):
            _scroll_action(ux,title,APP,page,wait_until)
            guard_state(ux,silent)
            row=wait_until(lambda: ordinary_row(ux,title,desc) if _focus(ux,APP) else None,
                           'one actionable row with exact ordinary title and description')
            ux.tap(row)
            wait_until(lambda:_focus(ux,SETTINGS),'native ordinary category settings')
            # Exact existing Android title corresponds to unique pre-existing
            # category ID; ensure no rename/recreate or peer setting change.
            ux.category_switch(category_title(priority))
            guard_state(ux,silent)
            ux.back()
            wait_until(lambda:_focus(ux,APP) and ux.candidates(page),'return to localized sound page')
            guard_state(ux,silent)
        if locale_tags(ux.adb('shell','cmd','locale','get-app-locales',APP,'--user','0'))!=('ru-RU' if lang=='ru' else 'en-US'):
            raise RuntimeError('Locale changed during observations')
        # Native selection did not change ordinary routing or permission.
        for case in ('fallback-min','fallback-low','fallback-default','fallback-high','fallback-max'):
            deliver(102,case,{})
            guard_state(ux,silent)
    finally:
        set_locale(ux,original)
    print('Actual ordinary localization and existing OS settings retained:',lang,flush=True)
