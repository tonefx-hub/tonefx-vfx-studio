"""LZO1X for the HTFW payload.

Valeton packs GP-150 V1.1.1+ with miniLZO's lzo1x_1_compress. The system liblzo2 runs the same
algorithm, and on GP-150 V1.1.1 its output is byte-identical to the stream in the official file,
so a rebuilt image can be produced on Linux/macOS without Valeton Suite's minilzo_plugin.dll.

If liblzo2 is not installed, decompression falls back to gp150-htfw/tools/lzo1x.py (pure Python,
slow); compression then needs liblzo2 (Debian/Ubuntu: apt install liblzo2-2).
"""
import ctypes
import ctypes.util
import os
import sys

_lib = None


def _load():
    global _lib
    if _lib is None:
        for name in (ctypes.util.find_library('lzo2'), 'liblzo2.so.2', 'liblzo2.dylib', 'lzo2.dll'):
            if not name:
                continue
            try:
                _lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        else:
            _lib = False
    return _lib or None


def available():
    return _load() is not None


def compress(data):
    lib = _load()
    if lib is None:
        raise RuntimeError('liblzo2 not found: install it (apt install liblzo2-2) to rebuild a packed image')
    data = bytes(data)
    cap = len(data) + len(data) // 16 + 64 + 3
    dst = ctypes.create_string_buffer(cap)
    n = ctypes.c_size_t(cap)
    wrk = ctypes.create_string_buffer(16384 * ctypes.sizeof(ctypes.c_void_p))   # LZO1X_1_MEM_COMPRESS
    r = lib.lzo1x_1_compress(data, ctypes.c_size_t(len(data)), dst, ctypes.byref(n), wrk)
    if r != 0:
        raise RuntimeError('lzo1x_1_compress returned %d' % r)
    return dst.raw[:n.value]


def decompress(data, out_len):
    lib = _load()
    if lib is not None:
        dst = ctypes.create_string_buffer(out_len)
        n = ctypes.c_size_t(out_len)
        r = lib.lzo1x_decompress_safe(bytes(data), ctypes.c_size_t(len(data)), dst, ctypes.byref(n), None)
        if r != 0:
            raise RuntimeError('lzo1x_decompress_safe returned %d' % r)
        return dst.raw[:n.value]
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(here, '..', '..', 'gp150-htfw', 'tools'))
    from lzo1x import lzo1x_decompress                    # noqa: E402  (fallback, pure Python)
    return lzo1x_decompress(bytes(data))[:out_len]
