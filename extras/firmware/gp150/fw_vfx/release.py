"""Release of the VFX firmware (releases/README.md): builds the image of each pedal into releases/bin/ and starts the notes.

    python -m fw_vfx.release v0.1.0-alpha3        (from devices/fx-valeton-gp150)

Never overwrites an image or the notes of a version: a published version does not change, a fix is a new version.
"""
import argparse
import hashlib
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVICE = HERE.parent
FIRMWARE = DEVICE.parents[2]                        # where the factory firmware files are, above the fx-studio
RELEASES = HERE / 'releases'
TARGETS = (('GP-150', 'V1.1.1', 'vfx-100-slots.json'), ('GP-180', 'V1.1.1', 'vfx-slots.json'))


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('version', help='vX.Y.Z or vX.Y.Z-alphaN')
    p.add_argument('--firmware', type=Path, default=FIRMWARE, help='folder of the factory firmware files')
    a = p.parse_args()
    if not re.fullmatch(r'v\d+\.\d+\.\d+(-(alpha|beta|rc)\d+)?', a.version):
        sys.exit('version: vX.Y.Z or vX.Y.Z-alphaN')
    notes = RELEASES / (a.version + '.md')
    builds = [(model, fw, recipe, a.firmware / ('%s Firmware %s.bin' % (model, fw)),
               RELEASES / 'bin' / ('%s_%s_vfx_%s.bin' % (model, fw, a.version))) for model, fw, recipe in TARGETS]
    for path in [notes] + [b[4] for b in builds]:
        if path.exists():
            sys.exit('%s already exists: use a new version' % path)
    for b in builds:
        if not b[3].is_file():
            sys.exit('factory firmware not found: %s' % b[3])
    (RELEASES / 'bin').mkdir(parents=True, exist_ok=True)

    rows = []
    for model, fw, recipe, factory, out in builds:
        subprocess.run([sys.executable, '-m', 'core', 'apply', str(factory), str(HERE / 'examples' / recipe), '-o', str(out)],
                       cwd=DEVICE, check=True)
        rows.append('| %s %s | `%s` | `%s` | `%s` | não testada |' %
                    (model, fw, out.name, recipe, hashlib.sha256(out.read_bytes()).hexdigest()))

    commit = subprocess.run(['git', 'describe', '--always', '--dirty'], cwd=DEVICE, check=True,
                            capture_output=True, text=True).stdout.strip()
    text = (RELEASES / 'TEMPLATE.md').read_text(encoding='utf-8')
    for key, value in (('VERSION', a.version), ('DATE', date.today().isoformat()), ('COMMIT', commit), ('IMAGES', '\n'.join(rows))):
        text = text.replace('{%s}' % key, value)
    notes.write_text(text, encoding='utf-8')
    print('notes: %s' % notes)


if __name__ == '__main__':
    main()
