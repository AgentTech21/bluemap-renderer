#!/usr/bin/env python3
"""Zero the world seed in Minecraft NBT files (level.dat, world_gen_settings.dat).

BlueMap reads these files for the level name, spawn point and dimension list, but
never the seed. The copy of the world sent to GitHub shouldn't carry it, so every
long tag called "seed" or "RandomSeed", at any depth, is set to 0 in place.

Usage: zero-seeds.py FILE...   (gzip-compressed NBT, as Minecraft writes them)
"""

import gzip
import os
import struct
import sys

SEED_NAMES = {b'seed', b'RandomSeed'}


class Walker:
    def __init__(self, data):
        self.data = bytearray(data)
        self.pos = 0
        self.zeroed = 0

    def take(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.data):
            raise ValueError('truncated NBT')
        return start

    def u16(self):
        return struct.unpack_from('>H', self.data, self.take(2))[0]

    def i32(self):
        return struct.unpack_from('>i', self.data, self.take(4))[0]

    def name(self):
        length = self.u16()
        start = self.take(length)
        return bytes(self.data[start : start + length])

    def payload(self, kind, name=None):
        if kind == 1:
            self.take(1)
        elif kind == 2:
            self.take(2)
        elif kind in (3, 5):
            self.take(4)
        elif kind == 4:
            start = self.take(8)
            if name in SEED_NAMES:
                if self.data[start : start + 8] != bytes(8):
                    self.data[start : start + 8] = bytes(8)
                    self.zeroed += 1
        elif kind == 6:
            self.take(8)
        elif kind == 7:
            self.take(self.i32())
        elif kind == 8:
            self.take(self.u16())
        elif kind == 9:
            item = self.data[self.take(1)]
            for _ in range(self.i32()):
                self.payload(item)
        elif kind == 10:
            while True:
                child = self.data[self.take(1)]
                if child == 0:
                    break
                self.payload(child, self.name())
        elif kind == 11:
            self.take(4 * self.i32())
        elif kind == 12:
            self.take(8 * self.i32())
        else:
            raise ValueError(f'unknown NBT tag type {kind} at byte {self.pos}')

    def walk(self):
        kind = self.data[self.take(1)]
        if kind != 10:
            raise ValueError('not an NBT compound')
        self.payload(kind, self.name())


def zero_file(path):
    with gzip.open(path, 'rb') as f:
        walker = Walker(f.read())
    walker.walk()
    if walker.zeroed:
        tmp = f'{path}.tmp'
        with gzip.open(tmp, 'wb') as f:
            f.write(walker.data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    # Check the result: read it back and make sure no seed is left.
    with gzip.open(path, 'rb') as f:
        check = Walker(f.read())
    check.walk()
    if check.zeroed:
        raise SystemExit(f'{path}: a seed is still set after zeroing')
    return walker.zeroed


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    for path in sys.argv[1:]:
        print(f'{path}: zeroed {zero_file(path)} seed value(s)')


if __name__ == '__main__':
    main()
