#!/usr/bin/env python3
"""Print the server's Minecraft and BlueMap versions as JSON, for copy-info.json.

The render job uses these, so it always matches the server without being edited:
  minecraft  the version that last saved the world, from level.dat in the world copy
  bluemap    the version of the BlueMap mod in the server's mods folder (disabled mods don't count)
One that can't be read is null, with the reason on stderr; the render job then stops and says so.

Usage: server-versions.py LEVEL_DAT MODS_DIR
"""

import glob
import gzip
import json
import os
import struct
import sys
import zipfile


def read_nbt(data):
    pos = 0

    def number(fmt):
        nonlocal pos
        value = struct.unpack_from('>' + fmt, data, pos)[0]
        pos += struct.calcsize(fmt)
        return value

    def text():
        nonlocal pos
        length = number('H')
        pos += length
        return data[pos - length : pos].decode('utf-8', 'replace')

    def payload(kind):
        if 1 <= kind <= 6:
            return number('bhiqfd'[kind - 1])
        if kind in (7, 11, 12):
            return [number({7: 'b', 11: 'i', 12: 'q'}[kind]) for _ in range(number('i'))]
        if kind == 8:
            return text()
        if kind == 9:
            item = number('b')
            return [payload(item) for _ in range(number('i'))]
        if kind == 10:
            out = {}
            while child := number('b'):
                name = text()
                out[name] = payload(child)
            return out
        raise ValueError(f'unknown NBT tag type {kind}')

    kind = number('b')
    text()
    return payload(kind)


def minecraft_version(level_dat):
    with gzip.open(level_dat, 'rb') as f:
        return str(read_nbt(f.read())['Data']['Version']['Name'])


def bluemap_version(mods_dir):
    found = []
    for path in sorted(glob.glob(os.path.join(glob.escape(mods_dir), '*.jar'))):
        try:
            with zipfile.ZipFile(path) as jar:
                mod = json.loads(jar.read('fabric.mod.json'), strict=False)
        except (KeyError, ValueError, zipfile.BadZipFile):
            continue  # not a Fabric mod
        if isinstance(mod, dict) and mod.get('id') == 'bluemap':
            found.append(str(mod['version']))
    if len(found) != 1:
        raise ValueError(f'expected one BlueMap mod in {mods_dir}, found {len(found)}')
    return found[0]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    versions = {}
    for name, read, source in (
        ('minecraft', minecraft_version, sys.argv[1]),
        ('bluemap', bluemap_version, sys.argv[2]),
    ):
        try:
            versions[name] = read(source)
        except Exception as error:
            print(f"could not read the {name} version: {error}", file=sys.stderr)
            versions[name] = None
    print(json.dumps(versions))


if __name__ == '__main__':
    main()
