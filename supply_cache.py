"""Optional Windows per-user protected storage for the domestic public client."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time


def require(value):
    if not value:
        raise ValueError("国内授权缓存不可用")


class _Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("buf", ct.c_void_p)]


def _dpapi(data, *, decrypt=False):
    require(0 < len(data) <= 131072)
    source = ct.create_string_buffer(data)
    b, result = _Blob(len(data), ct.addressof(source)), _Blob()
    fn = ct.windll.crypt32.CryptUnprotectData if decrypt else ct.windll.crypt32.CryptProtectData
    fn.argtypes = [ct.POINTER(_Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p,
                   wt.DWORD, ct.POINTER(_Blob)]
    fn.restype = wt.BOOL
    require(fn(ct.byref(b), None, None, None, None, 1, ct.byref(result)))
    try:
        return ct.string_at(result.buf, result.size)
    finally:
        ct.memset(result.buf, 0, result.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.buf))


@contextmanager
def locked(path):
    import msvcrt
    path = Path(path)
    require(path.is_absolute() and path.drive.upper() in {f"{c}:" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
            and path.suffix == ".dpapi" and ":" not in str(path)[2:]
            and path.parent.is_dir() and path.resolve() == path)
    drive_type = ct.windll.kernel32.GetDriveTypeW
    drive_type.argtypes = [wt.LPCWSTR]
    drive_type.restype = wt.UINT
    require(drive_type(path.anchor) == 3 and not path.is_reserved())
    guard = path.with_suffix(".lock")
    require(guard.resolve() == guard)
    with guard.open("a+b") as stream:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield path
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def load(path):
    with path.open("rb") as stream:
        obj = json.loads(_dpapi(stream.read(131073), decrypt=True))
    require(obj["resource"] == "https://agent.szlcsc.com/mcp"
            and re.fullmatch(r"[!-~]{1,512}", obj["client_id"])
            and re.fullmatch(r"[a-zA-Z0-9._~+/-]{1,16384}={0,2}", obj["access_token"])
            and (obj["refresh_token"] is None or re.fullmatch(r"[!-~]{1,16384}", obj["refresh_token"]))
            and (obj["expires_at"] is None or type(obj["expires_at"]) is int))
    return obj


def save(path, client_id, reply, previous=None):
    require(re.fullmatch(r"[!-~]{1,512}", client_id) and reply["token_type"].lower() == "bearer" and reply.get("scope", "mcp:invoke") == "mcp:invoke"
            and "error" not in reply and re.fullmatch(r"[a-zA-Z0-9._~+/-]{1,16384}={0,2}", reply["access_token"]))
    now = int(time.time())
    expiry = []
    for name in ("expires_in", "expires_at"):
        if name in reply and reply[name] is not None:
            require(re.fullmatch("[0-9]{1,12}", str(reply[name])))
            expiry.append(int(reply[name]) + (now if name == "expires_in" else 0))
    refresh = reply.get("refresh_token", previous)
    require(refresh is None or re.fullmatch(r"[!-~]{1,16384}", refresh))
    obj = dict(resource="https://agent.szlcsc.com/mcp", client_id=client_id,
               access_token=reply["access_token"], refresh_token=refresh,
               expires_at=min(expiry) if expiry else None)
    sealed = _dpapi(json.dumps(obj).encode())
    require(json.loads(_dpapi(sealed, decrypt=True)) == obj)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".sealed") as out:
        out.write(sealed)
        out.flush()
        os.fsync(out.fileno())
    if previous is None:
        # Windows rename refuses an existing destination, even under a race.
        os.rename(out.name, path)
    else:
        os.replace(out.name, path)
    require(load(path) == obj)
    return obj


def reuse(path, exchange):
    with locked(path) as path:
        obj = load(path)
        expires = obj["expires_at"]
        if expires is not None and expires <= time.time() + 90 and obj["refresh_token"]:
            response, _ = exchange("/oauth/token", dict(grant_type="refresh_token",
                                   refresh_token=obj["refresh_token"], client_id=obj["client_id"],
                                   resource=obj["resource"]))
            obj = save(path, obj["client_id"], response, obj["refresh_token"])
        require(obj["expires_at"] is None or obj["expires_at"] > time.time())
        return obj["access_token"]


def initialize():
    """Explicit one-shot enrollment only. Never reached by a lookup."""
    import supply_oauth
    with locked(os.environ["EMR_DOMESTIC_CACHE"]) as path:
        require(not os.path.lexists(path))
        path.with_suffix(".once").touch(exist_ok=False)
        with supply_oauth._authorize(path):
            load(path)


if __name__ == "__main__":
    try:
        require(sys.argv[1:] == ["--initialize"])
        initialize()
    except (Exception, KeyboardInterrupt):
        print("未确认国内授权缓存已就绪。请核对本机设置，勿重复授权。")
        raise SystemExit(2) from None
    print("已保存本人授权，后续国内操作请保留相同的缓存路径设置。")
