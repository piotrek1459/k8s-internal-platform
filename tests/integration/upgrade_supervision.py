#!/usr/bin/env python3
"""Exercise the real systemd wrapper and dead-coordinator startup fence.

Only a unique transient test unit and a private /tmp tree are created. No K3s,
platform installation, host network configuration or application data is touched.
Run as root on the disposable hosted Linux runner, not as a hermetic unit test.
"""
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import maintenance as m
import upgrade_transaction as t


def wait_for(predicate, seconds=35):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate(): return
        time.sleep(0.1)
    raise AssertionError('supervision condition did not converge')


def alive(pid):
    try: t.process_identity(pid); return True
    except (OSError, ValueError, IndexError): return False


def run():
    if os.geteuid() != 0 or sys.platform != 'linux' or Path('/proc/1/comm').read_text().strip() != 'systemd':
        raise SystemExit('This integration requires root on an owned disposable systemd Linux runner.')
    os.umask(0o077)
    unit = 'kip-upgrade-supervision-' + secrets.token_hex(8)
    with tempfile.TemporaryDirectory(prefix='kip-upgrade-unit-') as name:
        directory = Path(name)
        writer = directory / 'writer.py'
        writer.write_text('import os,signal,time\nfrom pathlib import Path\n'
                          'signal.signal(signal.SIGTERM,signal.SIG_IGN)\n'
                          'p=Path(' + repr(str(directory / 'heartbeat')) + ')\n'
                          'while True:\n p.write_text(str(time.monotonic()))\n time.sleep(.05)\n')
        coordinator = directory / 'coordinator.py'
        coordinator.write_text(
            'import json,os,subprocess,sys,time\nfrom pathlib import Path\n'
            'sys.path.insert(0,' + repr(str(ROOT / 'installer')) + ')\n'
            'import maintenance as m\nimport upgrade_transaction as t\n'
            'root=Path(' + repr(str(directory)) + ')\n'
            't.PERMIT=root/"permit.json"\n'
            'j=m.Journal(root/"journal");j.begin("upgrade",{},untouched=True)\n'
            't.permit(j)\n'
            # A separate POSIX session still belongs to the unit's control group.
            'child=subprocess.Popen([sys.executable,str(root/"writer.py")],start_new_session=True)\n'
            'm.atomic(root/"ready.json",json.dumps({"pid":os.getpid(),"child":child.pid}).encode())\n'
            'while True:time.sleep(.1)\n')
        wrapper = directory / 'platform-upgrade'
        command = b'/usr/bin/python3 /usr/local/lib/k8s-internal-platform-upgrade/upgrade_transaction.py'
        wrapper.write_bytes(t.WRAPPER.replace(b'--unit=platform-upgrade', ('--unit=' + unit).encode())
                            .replace(command, ('/usr/bin/python3 ' + str(coordinator)).encode()))
        wrapper.chmod(0o700)
        process = subprocess.Popen([str(wrapper), 'fixture'], cwd=directory,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            wait_for(lambda: (directory / 'ready.json').exists())
            value = json.loads((directory / 'ready.json').read_text())
            wait_for(lambda: (directory / 'heartbeat').exists())
            original_permit = t.PERMIT; t.PERMIT = directory / 'permit.json'
            try:
                assert t.boot_allowed('k3s', directory / 'journal')
                assert not t.boot_allowed('platform-network', directory / 'journal')
                subprocess.run(['/bin/systemctl', 'kill', '--kill-whom=main', '--signal=SIGKILL', unit + '.service'],
                               capture_output=True, check=True, timeout=10)
                wait_for(lambda: not alive(value['pid']))
                assert not t.boot_allowed('k3s', directory / 'journal')
                wait_for(lambda: not alive(value['child']))
                before = (directory / 'heartbeat').read_bytes()
                time.sleep(0.25)
                assert (directory / 'heartbeat').read_bytes() == before
                process.communicate(timeout=10)
                assert process.returncode != 0
                journal = json.loads((directory / 'journal/journal.json').read_text())
                assert journal['phase'] == 'fencing' and journal['untouched'] is True
            finally:
                t.PERMIT = original_permit
        finally:
            subprocess.run(['/bin/systemctl', 'stop', unit + '.service'], capture_output=True, timeout=35)
            subprocess.run(['/bin/systemctl', 'reset-failed', unit + '.service'], capture_output=True, timeout=10)
            if process.poll() is None:
                process.terminate(); process.communicate(timeout=10)
    print(json.dumps({'passed': True, 'realSystemd': True, 'coordinatorSIGKILL': True,
                      'detachedChildKilled': True, 'staleStartupPermitRefused': True,
                      'nativeK3sInstallationTested': False}))


if __name__ == '__main__': run()
