#!/usr/bin/env python3
"""Read only safe booleans from disposable device foreground-service state."""
import argparse
import re
import subprocess

APP = 'io.github.abr797.pulse'
SERVICE = 'com.zulip.flutter.ntf.NtfSubscriberService'
SERVICE_ID = '5133395'

def parse_state(services, notices):
    # Use only the target service record; unrelated foreground services do not count.
    records = re.split(r'(?m)^\s*\* ServiceRecord\{', services)
    matched = [record for record in records[1:] if SERVICE in record.splitlines()[0]]
    foreground = any(re.search(r'\bisForeground=true\b', record) for record in matched)
    visible = any(len(parts := line.strip().split('|')) >= 4
                  and parts[1] == APP and parts[2] == SERVICE_ID
                  and parts[3] == 'null' for line in notices.splitlines())
    return bool(matched), foreground, visible

def probe(adb):
    return parse_state(adb('shell','dumpsys','activity','services',APP),
                       adb('shell','cmd','notification','list'))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True,choices=['emulator-5560'])
    args=parser.parse_args()
    def adb(*command):
        return subprocess.check_output(['adb','-s',args.serial,*command],
                                       stderr=subprocess.DEVNULL,text=True,timeout=8)
    try:
        service, foreground, notice = probe(adb)
        print(f'FGS diagnostic: service={service} foreground={foreground} notice={notice}',flush=True)
    except (subprocess.SubprocessError,OSError):
        print('FGS diagnostic: state unavailable',flush=True)

if __name__ == '__main__': main()
