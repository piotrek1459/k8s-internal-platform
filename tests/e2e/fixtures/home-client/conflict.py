"""Owned exact-name conflict; no router/DNS configuration or host mutation."""
import json
import os
from pathlib import Path
import signal
import sys
import time
import dbus

pid=Path('/fixture/conflict.pid')
if sys.argv[1]=='stop':
    value=int(pid.read_text())
    assert b'/scripts/conflict.py' in Path('/proc/'+str(value)+'/cmdline').read_bytes()
    os.kill(value,signal.SIGTERM)
    raise SystemExit(0)
bus=dbus.SystemBus()
server=dbus.Interface(bus.get_object('org.freedesktop.Avahi','/'),'org.freedesktop.Avahi.Server')
group=dbus.Interface(bus.get_object('org.freedesktop.Avahi',server.EntryGroupNew()),'org.freedesktop.Avahi.EntryGroup')
group.AddAddress(-1,0,16,sys.argv[1],sys.argv[2]);group.Commit()
def close(*args):
    group.Free();bus.close();raise SystemExit(0)
signal.signal(signal.SIGTERM,close)
for _ in range(50):
    if int(group.GetState())==2:break
    time.sleep(.1)
else:raise AssertionError('Owned collision fixture could not publish first')
pid.write_text(str(os.getpid()));Path('/fixture/conflict-ready.json').write_text(json.dumps({'name':sys.argv[1]}))
while True:time.sleep(1)
