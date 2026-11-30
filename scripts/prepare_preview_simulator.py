import json
import os
from pathlib import Path
import re
import subprocess


def simctl(*args):
    return subprocess.check_output(['xcrun', 'simctl', *args], text=True)


def runtime_candidates(runtimes):
    # Hardware-specific images cannot shadow general runtimes of the same version.
    available = [r for r in runtimes if r.get('isAvailable') and
                 re.fullmatch(r'com[.]apple[.]CoreSimulator[.]SimRuntime[.]iOS-\d+(?:-\d+)*', r['identifier'])]
    return sorted(available, key=lambda r: tuple(map(int, r['version'].split('.'))), reverse=True)


def main():
    runtimes = runtime_candidates(json.loads(simctl('list', 'runtimes', '--json'))['runtimes'])
    if not runtimes:
        raise RuntimeError('No general iOS Simulator runtime available')
    types = json.loads(simctl('list', 'devicetypes', '--json'))['devicetypes']
    device_type = next((t for t in types if t['name'] == 'iPhone 17 Pro'), None)
    if device_type is None:
        device_type = next(t for t in reversed(types) if t['name'].startswith('iPhone') and 'Duo' not in t['name'])
    for runtime in runtimes:
        try:
            udid = simctl('create', 'DuckGram Preview ' + os.environ['GITHUB_RUN_ID'],
                          device_type['identifier'], runtime['identifier']).strip()
            break
        except subprocess.CalledProcessError:
            print('Runtime incompatible with preview device; trying next runtime', flush=True)
    else:
        raise RuntimeError('No compatible iOS Simulator runtime found')
    Path(os.environ['RUNNER_TEMP'], 'duckgram-simulator.txt').write_text(udid)
    subprocess.run(['xcrun', 'simctl', 'boot', udid], check=True)
    subprocess.run(['xcrun', 'simctl', 'bootstatus', udid, '-b'], check=True)
    print('Preview device', device_type['name'], runtime['version'], udid)


if __name__ == '__main__':
    main()
