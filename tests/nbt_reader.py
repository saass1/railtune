"""Testler icin bagimsiz, minik NBT okuyucu (yazicidan ayri kod)."""
import gzip
import struct
import zlib


def _read(data, pos, tid):
    if tid == 1:
        return struct.unpack_from(">b", data, pos)[0], pos + 1
    if tid == 2:
        return struct.unpack_from(">h", data, pos)[0], pos + 2
    if tid == 3:
        return struct.unpack_from(">i", data, pos)[0], pos + 4
    if tid == 4:
        return struct.unpack_from(">q", data, pos)[0], pos + 8
    if tid == 5:
        return struct.unpack_from(">f", data, pos)[0], pos + 4
    if tid == 6:
        return struct.unpack_from(">d", data, pos)[0], pos + 8
    if tid == 7:
        (n,) = struct.unpack_from(">i", data, pos)
        return data[pos + 4:pos + 4 + n], pos + 4 + n
    if tid == 8:
        (n,) = struct.unpack_from(">H", data, pos)
        return data[pos + 2:pos + 2 + n].decode("utf-8"), pos + 2 + n
    if tid == 9:
        sub, n = struct.unpack_from(">bi", data, pos)
        pos += 5
        out = []
        for _ in range(n):
            v, pos = _read(data, pos, sub)
            out.append(v)
        return out, pos
    if tid == 10:
        out = {}
        while True:
            t = data[pos]
            pos += 1
            if t == 0:
                return out, pos
            (n,) = struct.unpack_from(">H", data, pos)
            name = data[pos + 2:pos + 2 + n].decode("utf-8")
            pos += 2 + n
            out[name], pos = _read(data, pos, t)
    if tid in (11, 12):
        (n,) = struct.unpack_from(">i", data, pos)
        fmt, size = (">i", 4) if tid == 11 else (">q", 8)
        vals = [struct.unpack_from(fmt, data, pos + 4 + i * size)[0] for i in range(n)]
        return vals, pos + 4 + n * size
    raise ValueError("bilinmeyen NBT tipi %d" % tid)


def parse(data):
    assert data[0] == 10, "kok compound degil"
    (n,) = struct.unpack_from(">H", data, 1)
    value, end = _read(data, 3 + n, 10)
    assert end == len(data), "artik bayt var"
    return value


def read_gz(path):
    with gzip.open(path, "rb") as f:
        return parse(f.read())


def read_region(path):
    with open(path, "rb") as f:
        data = f.read()
    chunks = []
    for i in range(1024):
        (loc,) = struct.unpack_from(">I", data, i * 4)
        if not loc:
            continue
        off = (loc >> 8) * 4096
        length, comp = struct.unpack_from(">IB", data, off)
        assert comp == 2
        chunks.append(parse(zlib.decompress(data[off + 5:off + 4 + length])))
    return chunks
