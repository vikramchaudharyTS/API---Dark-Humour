"""Windows: does the lock really hold? Asks Windows who may change the code and read the keys.

The AI runs as LOCAL SERVICE, a built-in account with no password and no access to
anyone's files. The code is in Program Files, which that account (and you, without the
administrator prompt) can only read.
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path

from jarvis_common.system import brain_home

AI_ACCOUNT = "S-1-5-19"  # LOCAL SERVICE
# Every group that account belongs to: everyone, signed-in users, Users, service, batch, "local".
AI_GROUPS = {AI_ACCOUNT, "S-1-1-0", "S-1-5-11", "S-1-5-32-545", "S-1-5-6", "S-1-5-3", "S-1-2-0", "S-1-5-15"}

READ = 0x1 | 0x80000000 | 0x10000000
TAKE_OVER = 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x10000000  # delete (child), change permissions or owner, everything
WRITE = TAKE_OVER | 0x2 | 0x4 | 0x10 | 0x100 | 0x40000000
INHERIT_ONLY = 0x8


def access_list(path: Path) -> list[tuple[str, int]]:
    """(account id, rights) for every "allow" entry that applies to this file or folder."""
    advapi, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi.GetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32, *[ctypes.c_void_p] * 5]
    acl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    error = advapi.GetNamedSecurityInfoW(str(path), 1, 4, None, None, ctypes.byref(acl), None, ctypes.byref(descriptor))
    if error:
        raise ctypes.WinError(error)
    try:
        if not acl.value:
            return [("S-1-1-0", 0x10000000)]  # no list at all means everyone may do everything
        entries = []
        for index in range(ctypes.c_uint16.from_address(acl.value + 4).value):
            ace = ctypes.c_void_p()
            if not advapi.GetAce(acl, index, ctypes.byref(ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            kind, flags = ctypes.c_uint8.from_address(ace.value).value, ctypes.c_uint8.from_address(ace.value + 1).value
            if kind != 0 or flags & INHERIT_ONLY:
                continue
            sid = ctypes.c_wchar_p()
            if not advapi.ConvertSidToStringSidW(ace.value + 8, ctypes.byref(sid)):
                raise ctypes.WinError(ctypes.get_last_error())
            entries.append((sid.value, ctypes.c_uint32.from_address(ace.value + 4).value))
            kernel.LocalFree(ctypes.cast(sid, ctypes.c_void_p))
        return entries
    finally:
        kernel.LocalFree(descriptor)


def ai_may(path: Path, rights: int) -> bool:
    return any(sid in AI_GROUPS and mask & rights for sid, mask in access_list(path))


def _i_can_write_in(folder: Path) -> bool:
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def problems(cfg) -> list[str]:
    found = []
    if ctypes.windll.shell32.IsUserAnAdmin():
        found.append("the gate runs as administrator, so an approved command could change it; start Jarvis normally")
    roots = [cfg.code_dir, Path(sys.prefix)]
    for root in roots:
        if _i_can_write_in(root):
            found.append(f"{root} can be changed without the administrator prompt")
    try:
        parents = {parent for root in roots for parent in root.parents}
        for path in {p for root in roots for p in (root, *root.rglob("*"))} | {cfg.key_hash_file}:
            if ai_may(path, WRITE):
                found.append(f"{path} can be changed by the AI's account")
        found += [f"{path} can be replaced by the AI's account" for path in parents if ai_may(path, TAKE_OVER)]
        if cfg.data_dir.exists() and ai_may(cfg.data_dir, READ | WRITE):
            found.append(f"{cfg.data_dir} can be read by the AI's account")
    except OSError as err:
        found.append(f"could not check the permissions: {err}")
    key = brain_home() / "gate.key"
    try:
        os.close(os.open(key, os.O_RDONLY))
        found.append(f"{key} can be read by you, so the gate can't tell the AI's account from other programs")
    except PermissionError:
        pass
    except OSError:
        found.append("the AI's key is missing; run the installer again")
    return found[:10]
