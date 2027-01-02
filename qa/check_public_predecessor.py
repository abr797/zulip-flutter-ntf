"""Read-only, fail-closed check of the reviewed public predecessor metadata.

Does not establish the downloaded APK bytes/signer or candidate monotonicity;
the actual APK and final release gates must still independently verify those.
"""
import json
import os
from pathlib import Path
import stat
import sys

MAX_JSON = 1024 * 1024
RELEASE = {'id':501506237, 'tag_name':'pulse-v30.0.275-1',
           'draft':False, 'prerelease':False}
ASSET = {'id':961021306, 'name':'pulse.apk', 'state':'uploaded', 'size':82578959,
         'digest':'sha256:d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d',
         'browser_download_url':'https://github.com/abr797/zulip-flutter-ntf/releases/download/pulse-v30.0.275-1/pulse.apk'}


def unique(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise ValueError('Duplicate public metadata field')
        value[key]=item
    return value


def matches(actual, expected):
    return isinstance(actual,dict) and all(type(actual.get(k)) is type(v) and actual[k]==v for k,v in expected.items())


def check(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=MAX_JSON:raise ValueError('Unexpected public metadata file')
        data=stream.read(MAX_JSON+1)
        if len(data)!=info.st_size:raise ValueError('Public metadata read incomplete')
    value=json.loads(data,object_pairs_hook=unique)
    if not matches(value,RELEASE):raise ValueError('Unexpected latest public release')
    assets=value.get('assets')
    if not isinstance(assets,list) or len(assets)!=1 or not matches(assets[0],ASSET):
        raise ValueError('Unexpected public predecessor asset')


def main():
    try:
        if len(sys.argv)!=2:raise ValueError('Expected public release JSON')
        check(Path(sys.argv[1]))
    except (OSError,ValueError,TypeError,RecursionError):
        print('Public predecessor BLOCKED: live latest release metadata differs or is unreadable',file=sys.stderr)
        return 1
    print('Exact current public predecessor metadata verified; actual APK/version/signer gates still required')
    return 0


if __name__=='__main__':raise SystemExit(main())
