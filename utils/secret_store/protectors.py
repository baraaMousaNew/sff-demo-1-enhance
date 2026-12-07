"""How saved secret values are protected at rest (Strategy). The store only calls protect/unprotect."""
import base64
import ctypes
import sys
from abc import ABC, abstractmethod


class SecretProtector(ABC):
    name: str

    @abstractmethod
    def protect(self, value: str) -> str:
        """Plain value -> text safe to write to the secrets file."""

    @abstractmethod
    def unprotect(self, stored: str) -> str:
        """Text from the secrets file -> plain value."""


class PlainProtector(SecretProtector):
    """No encryption; only used off Windows. The file records "protection": "plain" so this is visible."""
    name = "plain"

    def protect(self, value: str) -> str:
        return value

    def unprotect(self, stored: str) -> str:
        return stored


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


class DpapiProtector(SecretProtector):
    """Windows DPAPI (CryptProtectData): only the same Windows user on the same machine can decrypt."""
    name = "dpapi"
    _ENTROPY = b"sff-demo secret store"

    def protect(self, value: str) -> str:
        return base64.b64encode(self._call("CryptProtectData", value.encode("utf-8"))).decode("ascii")

    def unprotect(self, stored: str) -> str:
        return self._call("CryptUnprotectData", base64.b64decode(stored)).decode("utf-8")

    def _call(self, function: str, data: bytes) -> bytes:
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        buffer = ctypes.create_string_buffer(data, len(data))
        entropy_buffer = ctypes.create_string_buffer(self._ENTROPY, len(self._ENTROPY))
        blob_in = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        entropy = _Blob(len(self._ENTROPY), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
        blob_out = _Blob()
        flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN
        ok = getattr(crypt32, function)(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, flags,
                                        ctypes.byref(blob_out))
        if not ok:
            raise OSError(f"{function} failed (Windows error {ctypes.GetLastError()})")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)


def default_protector() -> SecretProtector:
    return DpapiProtector() if sys.platform == "win32" else PlainProtector()


PROTECTORS = {p.name: p for p in (PlainProtector, DpapiProtector)}
