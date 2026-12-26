"""The saved credential belongs to this Windows user and is never served as a file."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _protect(raw: bytes, *, decrypt=False) -> bytes:
    if os.name != "nt":
        raise OSError("Use DASHSCOPE_API_KEY outside Windows.")

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    crypto = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buf))
    result = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN. The default scope is the current Windows account.
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        kernel.LocalFree(result.data)


class CredentialStore:
    def __init__(self, directory: Path):
        self.path = directory / "recognition.dpapi"
        self.environment_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        self.read_error = False

    def load(self) -> str:
        if self.environment_key:
            return self.environment_key
        try:
            return _protect(self.path.read_bytes(), decrypt=True).decode("ascii")
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeError):
            self.read_error = True
            return ""

    def save(self, key: str) -> None:
        protected = _protect(key.encode("ascii"))
        with NamedTemporaryFile(dir=self.path.parent, suffix=".dpapi.tmp", delete=False) as f:
            temp = Path(f.name)
            try:
                f.write(protected)
            except OSError:
                f.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            temp.replace(self.path)
            self.read_error = False
        finally:
            temp.unlink(missing_ok=True)

    def forget(self) -> None:
        self.path.unlink(missing_ok=True)
        self.read_error = False
