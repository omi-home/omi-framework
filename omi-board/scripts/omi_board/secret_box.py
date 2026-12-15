"""Seal account secrets for board.db: Windows DPAPI (bound to the Windows user), plain UTF-8 elsewhere."""
import sys

from .shared.domain.errors import BoardError

_DESCRIPTION = "omi-board"
_UNDECRYPTABLE = "secret cannot be decrypted by this Windows user"

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _PBlob = ctypes.POINTER(_Blob)
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Typed so 64-bit pointers are not truncated to a C int.
    _crypt32.CryptProtectData.argtypes = [_PBlob, wintypes.LPCWSTR, _PBlob, ctypes.c_void_p, ctypes.c_void_p,
                                          wintypes.DWORD, _PBlob]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [_PBlob, ctypes.POINTER(wintypes.LPWSTR), _PBlob, ctypes.c_void_p,
                                            ctypes.c_void_p, wintypes.DWORD, _PBlob]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _UI_FORBIDDEN = 0x1  # CRYPTPROTECT_UI_FORBIDDEN: never prompt

    def _in(data: bytes) -> _Blob:
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))

    def _out(blob: _Blob) -> bytes:
        try:
            return ctypes.string_at(blob.pbData, blob.cbData)
        finally:
            _kernel32.LocalFree(blob.pbData)

    def seal(plain: str) -> bytes:
        src, dst = _in(plain.encode("utf-8")), _Blob()
        if not _crypt32.CryptProtectData(ctypes.byref(src), _DESCRIPTION, None, None, None, _UI_FORBIDDEN,
                                         ctypes.byref(dst)):
            raise BoardError(f"secret cannot be encrypted (Windows error {ctypes.get_last_error()})")
        return _out(dst)

    def open_(blob: bytes) -> str:
        src, dst = _in(bytes(blob)), _Blob()
        if not _crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, _UI_FORBIDDEN,
                                           ctypes.byref(dst)):
            raise BoardError(_UNDECRYPTABLE)
        try:
            return _out(dst).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BoardError(_UNDECRYPTABLE) from exc

else:
    # shortcut: plain text off Windows, use the OS keychain when the board runs there
    def seal(plain: str) -> bytes:
        return plain.encode("utf-8")

    def open_(blob: bytes) -> str:
        try:
            return bytes(blob).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BoardError("secret cannot be decoded") from exc


def hint(plain: str) -> str:
    """ASCII "..." + the last 4 characters; just "..." when the secret is shorter than 8 (4 would give away too much).

    ASCII only: a Windows console decoding UTF-8 as cp1252 shows a non-ASCII ellipsis as mojibake.
    """
    return "..." + plain[-4:] if len(plain) >= 8 else "..."
