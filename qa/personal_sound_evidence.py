"""Host-only evidence predicates for Stage B on the disposable API33 device.

These do not perform a device check or establish physical audibility. Unknown
or malformed active records never count as absence or as DND interception.
The caller must prove a fresh event and the actual OS/UI action independently.
"""
import re
from urllib.parse import parse_qsl

APP = 'io.github.abr797.pulse'
PERSONAL = re.compile(r'ntf-message-personal-([0-9a-f]{64})-[0-9a-f]{64}')
TAG = re.compile(r'ntf-message:([0-9a-f]{64}):([A-Za-z0-9]{12}|test:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})')
MEDIA = re.compile(r'(content://media/internal/audio/media/[1-9][0-9]*)(?:\?([^#]+))?')


def active_interception(report, key, channel, importance, *, local_test=False):
    """Return exact live record mIntercept (bool), or None for unknown."""
    fields = key.split('|')
    owner = PERSONAL.fullmatch(channel)
    ordinary = re.fullmatch(r'ntf-message-[1-5]', channel)
    if (len(fields) != 5 or fields[0] != '0' or fields[1] != APP
            or fields[2] != '5133382' or not fields[4].isdigit()
            or importance not in range(1, 6) or not (owner or ordinary)):
        return None
    tag = TAG.fullmatch(fields[3])
    if not tag or tag[2].startswith('test:') != local_test or (owner and tag[1] != owner[1]):
        return None
    sections = list(re.finditer(r'(?m)^  Notification List:[ \t]*$', report))
    if len(sections) != 1:
        return None
    tail = report[sections[0].end()+1:]
    boundary = re.search(r'(?m)^(?: {0,2}\S| {0,2}$)', tail)
    if boundary is None or boundary.start() == len(tail):
        return None
    active = tail[:boundary.start()]
    rows = list(re.finditer(r'(?m)^    NotificationRecord\([^\n]*$', active))
    matches = []
    for i, header in enumerate(rows):
        body = active[header.end():rows[i+1].start() if i+1 < len(rows) else len(active)]
        keys = re.findall(r'(?m)^      key=([^\r\n]*)$', body)
        header_keys = re.findall(r'\bkey=([^\s]+): ', header[0])
        if key not in keys and key not in header_keys:
            continue
        if (keys != [key] or header_keys != [key]
                or re.findall(r'\bpkg=([^\s]+)', header[0]) != [APP]
                or re.findall(r'\bimportance=([^\s]+)', header[0]) != [str(importance)]):
            return None
        flags = re.findall(r'(?m)^      mIntercept=([^\r\n]*)$', body)
        channels = re.findall(r'(?m)^      effectiveNotificationChannel=([^\r\n]*)$', body)
        if (flags not in (['true'], ['false']) or len(channels) != 1
                or not channels[0].startswith("NotificationChannel{mId='"+channel+"',")
                or re.findall(r"\bmId=([^,}]+)", channels[0]) != ["'"+channel+"'"]
                or re.findall(r"\bmImportance=([^,}]+)", channels[0]) != [str(importance)]):
            return None
        if local_test:
            # API33 NotificationRecord.dump prints record fields at six
            # spaces and dumpNotification at prefix+prefix (twelve).
            blocks = list(re.finditer(r'(?m)^      (notification|publicNotification)=$', body))
            if [b[1] for b in blocks] != ['notification', 'publicNotification']:
                return None
            primary = body[blocks[0].end():blocks[1].start()]
            if (re.findall(r'(?m)^            contentIntent=([^\r\n]*)$', primary) != ['null']
                    or re.findall(r'(?m)^ +contentIntent=([^\r\n]*)$', body) != ['null']):
                return None
        matches.append(flags[0] == 'true')
    return matches[0] if len(matches) == 1 else None


def concrete_tone(sound):
    """Identity of a bundled API33 MediaStore tone, not an alias or title."""
    match = MEDIA.fullmatch(sound)
    if not match:
        return None
    query = match[2]
    if query is not None:
        if re.search(r'%(?![0-9a-fA-F]{2})', query):
            return None
        try:
            items = parse_qsl(query, strict_parsing=True, errors='strict', keep_blank_values=True)
        except (ValueError, UnicodeError):
            return None
        if (len(items) != 2 or set(k for k, _ in items) != {'title', 'canonical'}
                or dict(items)['canonical'] != '1' or not dict(items)['title']):
            return None
    return match[1]


def _preference(category, row):
    """Validate target row from existing live-package channel_preferences."""
    sound, importance, bypass, line = row
    if not line.startswith("NotificationChannel{mId='"+category+"'"):
        return None
    def values(field):
        return re.findall(r'\bm'+field+r'=([^,}]+)', line)
    locked = values('UserLockedFields')
    if (values('Sound') != [sound] or values('Importance') != [str(importance)]
            or values('BypassDnd') != [bypass] or bypass != 'false'
            or values('Deleted') != ['false'] or len(locked) != 1
            or not re.fullmatch(r'[0-9a-fA-F]+', locked[0])):
        return None
    return int(locked[0], 16)


def distinct_personal_tones(first, row_a, second, row_b):
    a, b = PERSONAL.fullmatch(first), PERSONAL.fullmatch(second)
    if not a or not b or first == second or a[1] != b[1]:
        return False
    locks = (_preference(first, row_a), _preference(second, row_b))
    if any(lock is None or not lock & 0x20 for lock in locks):
        return False
    tones = (concrete_tone(row_a[0]), concrete_tone(row_b[0]))
    return all(tones) and tones[0] != tones[1] and row_a[1] == row_b[1] == 3


def sound_only_transition(before, after, category):
    """An exact sound-only user-lock transition with unchanged peer records."""
    if (not PERSONAL.fullmatch(category) or set(before) != set(after)
            or category not in before or any(before[k] != after[k] for k in before if k != category)):
        return False
    old, new = before[category], after[category]
    old_lock, new_lock = _preference(category, old), _preference(category, new)
    tone = concrete_tone(new[0])
    if (old_lock is None or new_lock is None or new_lock != (old_lock | 0x20)
            or not tone or tone == concrete_tone(old[0]) or old[1:3] != new[1:3]
            or old[1] != 3):
        return False
    def stable(line):
        return re.sub(r'\bm(?:Sound|UserLockedFields)=[^,}]+', '', line)
    return stable(old[3]) == stable(new[3])
