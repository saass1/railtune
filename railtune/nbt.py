"""Minik NBT yazici (disaridan kutuphane gerekmez)."""
import struct


class Byte(int):
    pass


class Short(int):
    pass


class Int(int):
    pass


class Long(int):
    pass


class Float(float):
    pass


class Double(float):
    pass


class ByteArray(bytes):
    pass


class IntArray(list):
    pass


class LongArray(list):
    pass


class TList(list):
    def __init__(self, tid, items=()):
        super().__init__(items)
        self.tid = tid


(T_BYTE, T_SHORT, T_INT, T_LONG, T_FLOAT, T_DOUBLE, T_BYTEARRAY, T_STRING,
 T_LIST, T_COMPOUND, T_INTARRAY, T_LONGARRAY) = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12

# The typed subclasses must be checked before plain str/dict.
_TYPES = ((Byte, T_BYTE), (Short, T_SHORT), (Int, T_INT), (Long, T_LONG),
          (Float, T_FLOAT), (Double, T_DOUBLE), (ByteArray, T_BYTEARRAY),
          (IntArray, T_INTARRAY), (LongArray, T_LONGARRAY), (TList, T_LIST))


def _tid(v):
    for cls, tid in _TYPES:
        if isinstance(v, cls):
            return tid
    if isinstance(v, str):
        return T_STRING
    if isinstance(v, dict):
        return T_COMPOUND
    raise TypeError("NBT tipi belirsiz: %r" % (v,))


def _w(buf, v, tid):
    if tid == T_BYTE:
        buf += struct.pack(">b", v)
    elif tid == T_SHORT:
        buf += struct.pack(">h", v)
    elif tid == T_INT:
        buf += struct.pack(">i", v)
    elif tid == T_LONG:
        buf += struct.pack(">q", v)
    elif tid == T_FLOAT:
        buf += struct.pack(">f", v)
    elif tid == T_DOUBLE:
        buf += struct.pack(">d", v)
    elif tid == T_BYTEARRAY:
        buf += struct.pack(">i", len(v)) + bytes(v)
    elif tid == T_STRING:
        b = v.encode("utf-8")
        buf += struct.pack(">H", len(b)) + b
    elif tid == T_LIST:
        buf += struct.pack(">bi", v.tid, len(v))
        for item in v:
            _w(buf, item, v.tid)
    elif tid == T_COMPOUND:
        for k, x in v.items():
            t = _tid(x)
            kb = k.encode("utf-8")
            buf += bytes([t]) + struct.pack(">H", len(kb)) + kb
            _w(buf, x, t)
        buf += b"\x00"
    elif tid == T_INTARRAY:
        buf += struct.pack(">i", len(v))
        for x in v:
            buf += struct.pack(">i", x)
    elif tid == T_LONGARRAY:
        buf += struct.pack(">i", len(v))
        for x in v:
            buf += struct.pack(">q", x)
    else:
        raise ValueError(tid)


def nbt_bytes(root, name=""):
    buf = bytearray()
    nb = name.encode("utf-8")
    buf += bytes([T_COMPOUND]) + struct.pack(">H", len(nb)) + nb
    _w(buf, root, T_COMPOUND)
    return bytes(buf)
