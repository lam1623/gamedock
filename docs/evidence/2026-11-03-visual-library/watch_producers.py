"""Wait for the exact two owned CLI producers; report terminal unit state and result handles."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

units = ['gamedock-visual-ui-v1.service', 'gamedock-visual-media-v1.service']
seen: set[str] = set()
environment = {**os.environ, 'HOME': '/home/lino', 'XDG_RUNTIME_DIR': '/run/user/1000',
               'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/run/user/1000/bus'}
while len(seen) < len(units):
    for unit in units:
        if unit in seen:
            continue
        result = subprocess.run(['systemctl', '--user', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID',
                                 '-p', 'ExecMainStatus', '-p', 'Result'], text=True, capture_output=True,
                                env=environment)
        if result.returncode:
            raise RuntimeError(f'Cannot inspect owned unit {unit}: {result.stderr.strip()}')
        values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        if values.get('ActiveState') not in ('active', 'activating', 'deactivating'):
            print(json.dumps({'unit': unit, **values}), flush=True)
            role = 'ui' if '-ui-' in unit else 'media'
            path = Path('/home/lino')/f'.hermes/cache/scratch/gamedock-visual-{role}-result.json'
            if path.is_file() and path.stat().st_size:
                try:
                    raw = json.loads(path.read_text())
                    rows = raw if isinstance(raw, list) else [raw]
                    data = next((row for row in reversed(rows) if isinstance(row, dict)
                                 and row.get('type') == 'result'), rows[-1])
                    print(json.dumps({'role': role, 'session_id': data.get('session_id'),
                                      'is_error': data.get('is_error'), 'result_file': str(path)}), flush=True)
                except ValueError:
                    print(json.dumps({'role': role, 'result': 'invalid json'}), flush=True)
            seen.add(unit)
    if len(seen) < len(units):
        time.sleep(15)
