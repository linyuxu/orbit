"""The folders a page shows, watched as PyCharm's fsnotifier does: a file made, removed or renamed there (by an agent, a
terminal, Finder) shows within a second, not at the next poll. Content changes are not watched (the tree lists names).

- macOS: FSEvents, one stream per folder (the kernel's; nothing runs while nothing changes). Its events name the
  directory whose entries changed: one in the folder's tree (git-ignored ones and .git are not), or the folder itself.
- Linux: inotify, a watch on each directory of the folder's tree (git-ignored ones not; the watches follow the tree
  each time it is read). Out of watches (fs.inotify.max_user_watches): that folder is polled instead.
- Elsewhere, or when the above fails: polling the directories' mtimes, as often as keeps it under 2% of a core (a
  folder of 1 920 directories every second; one of 17 500, 0.1 s a look, every 5 s).

TreeWatch.want(root, base, dirs) says a page asked for root (base: its real path, dirs: its tree's directories,
relative); notify(root) is called once its entries settle (0.3 s after the last change; a big folder's reads are kept
apart by twice what the last one took). A folder nobody asked for in IDLE s is no longer watched.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
import struct
import sys
import threading
import time
from typing import Callable

SETTLE = 0.3  # seconds of quiet before a change is told
IDLE = 600.0  # a folder nobody asked for this long is let go
POLL_SHARE = 0.02  # polling: at most this share of a core per folder


class _Root:
    def __init__(self, root: str, base: str, dirs: set[str]):
        self.root, self.base, self.dirs = root, base, dirs
        self.used = time.time()
        self.kind = ""  # "fsevents" · "inotify" · "poll"
        self.dirty_at = 0.0  # when the last change came (0: none waiting)
        self.told_at = 0.0
        self.read_s = 0.0  # what its last read took (the notify call)
        self.handle = None  # the backend's (a stream; wds; a snapshot)


class TreeWatch:
    def __init__(self, notify: Callable[[str], None], backend: str = ""):
        self.notify = notify
        self.roots: dict[str, _Root] = {}
        self.lock = threading.Lock()
        want = backend or os.environ.get("ORBIT_TREE_WATCH", "")
        self.backend = want or ("fsevents" if sys.platform == "darwin" else "inotify" if sys.platform.startswith("linux") else "poll")
        self._fse = self._ino = None
        try:
            if self.backend == "fsevents":
                self._fse = _FSEvents(self._changed)
            elif self.backend == "inotify":
                self._ino = _Inotify(self._changed_wd)
        except OSError:
            self.backend = "poll"
        threading.Thread(target=self._loop, daemon=True, name="treewatch").start()

    # ------------------------------------------------------------------ asked
    def want(self, root: str, base: str, dirs: set[str]) -> str:
        """root asked for (its tree just read: base, dirs); watched from now on. Its kind of watch."""
        with self.lock:
            r = self.roots.get(root)
            if r is None:
                r = self.roots[root] = _Root(root, base, set(dirs))
                self._start(r)
            else:
                r.used = time.time()
                if dirs is not None and dirs != r.dirs:
                    r.dirs = set(dirs)
                    self._sync(r)
            return r.kind

    def touch(self, root: str) -> str:
        """root asked for again (its tree as kept): still wanted. Its kind of watch ("" when not watched)."""
        with self.lock:
            r = self.roots.get(root)
            if r is None:
                return ""
            r.used = time.time()
            return r.kind

    def kind(self, root: str) -> str:
        with self.lock:
            r = self.roots.get(root)
            return r.kind if r else ""

    def close(self) -> None:
        with self.lock:
            for r in list(self.roots.values()):
                self._stop(r)
            self.roots.clear()

    # ------------------------------------------------------------------ backends
    def _start(self, r: _Root) -> None:
        if self._fse is not None and self._fse.add(r):
            r.kind = "fsevents"
        elif self._ino is not None and self._ino.add(r):
            r.kind = "inotify"
        else:
            r.kind = "poll"
            r.handle = _snapshot(r)

    def _sync(self, r: _Root) -> None:
        if r.kind == "inotify" and not self._ino.sync(r):
            self._ino.remove(r)
            r.kind, r.handle = "poll", _snapshot(r)
        elif r.kind == "poll":
            r.handle = _snapshot(r)

    def _stop(self, r: _Root) -> None:
        if r.kind == "fsevents":
            self._fse.remove(r)
        elif r.kind == "inotify":
            self._ino.remove(r)

    def _changed(self, r: _Root, path: str) -> None:
        """FSEvents: the directory at path changed (its entries); a change only if it is one of the tree's."""
        rel = os.path.relpath(path.rstrip("/"), r.base) if path.rstrip("/") != r.base else ""
        if rel.startswith(".."):
            return
        parts = rel.split(os.sep) if rel else []
        if ".git" in parts:
            return
        if rel and rel not in r.dirs:
            return  # (a git-ignored folder's churn: a build, a cache)
        self._dirty(r)

    def _changed_wd(self, roots: list[_Root]) -> None:
        for r in roots:
            self._dirty(r)

    def _dirty(self, r: _Root) -> None:
        with self.lock:
            if not r.dirty_at:
                r.dirty_at = time.time()
            else:
                r.dirty_at = time.time()

    # ------------------------------------------------------------------ the loop: settle, tell, poll, let go
    def _loop(self) -> None:
        while True:
            time.sleep(0.1)
            now = time.time()
            tell, polls, gone = [], [], []
            with self.lock:
                for r in self.roots.values():
                    if now - r.used > IDLE:
                        gone.append(r)
                        continue
                    gap = max(SETTLE, 2 * r.read_s)  # (a big folder's reads kept apart)
                    if r.dirty_at and now - r.dirty_at >= SETTLE and now - r.told_at >= gap:
                        r.dirty_at = 0.0
                        r.told_at = now
                        tell.append(r)
                    if r.kind == "poll" and r.handle is not None and now >= r.handle["next"]:
                        polls.append(r)
                for r in gone:
                    self._stop(r)
                    self.roots.pop(r.root, None)
            for r in polls:
                if _poll(r):
                    self._dirty(r)
            for r in tell:
                t0 = time.time()
                try:
                    self.notify(r.root)
                except Exception:  # noqa: BLE001 - a failed read must not end the watch
                    pass
                r.read_s = time.time() - t0


# ---------------------------------------------------------------------- polling
def _snapshot(r: _Root) -> dict:
    ds = [os.path.join(r.base, d) if d else r.base for d in sorted(r.dirs | {""})]
    t0 = time.perf_counter()
    snap = {d: _mtime(d) for d in ds}
    cost = time.perf_counter() - t0
    every = min(30.0, max(1.0, cost / POLL_SHARE))
    return {"dirs": ds, "snap": snap, "every": every, "next": time.time() + every}


def _mtime(p: str) -> int:
    try:
        return os.stat(p).st_mtime_ns
    except OSError:
        return -1


def _poll(r: _Root) -> bool:
    h = r.handle
    changed = False
    for d in h["dirs"]:
        m = _mtime(d)
        if m != h["snap"].get(d):
            h["snap"][d] = m
            changed = True
    h["next"] = time.time() + h["every"]
    return changed


# ---------------------------------------------------------------------- macOS: FSEvents
class _FSEvents:
    """One FSEventStream per folder, on a dispatch queue of its own (no run loop of ours)."""
    NO_DEFER, WATCH_ROOT = 0x2, 0x4
    SINCE_NOW = 0xFFFFFFFFFFFFFFFF
    MUST_SCAN, USER_DROPPED, KERNEL_DROPPED, ROOT_CHANGED = 0x1, 0x2, 0x4, 0x20
    CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                          ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64))

    def __init__(self, changed):
        self.changed = changed
        cs = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        sysl = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self.cs, self.cf = cs, cf
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFArrayCreate.restype = ctypes.c_void_p
        cf.CFArrayCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        self.array_cbs = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeArrayCallBacks"))
        cs.FSEventStreamCreate.restype = ctypes.c_void_p
        cs.FSEventStreamCreate.argtypes = [ctypes.c_void_p, self.CB, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64,
                                           ctypes.c_double, ctypes.c_uint32]
        for f in ("FSEventStreamStart",):
            getattr(cs, f).restype = ctypes.c_bool
            getattr(cs, f).argtypes = [ctypes.c_void_p]
        for f in ("FSEventStreamStop", "FSEventStreamInvalidate", "FSEventStreamRelease"):
            getattr(cs, f).restype = None
            getattr(cs, f).argtypes = [ctypes.c_void_p]
        cs.FSEventStreamSetDispatchQueue.restype = None
        cs.FSEventStreamSetDispatchQueue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        sysl.dispatch_queue_create.restype = ctypes.c_void_p
        sysl.dispatch_queue_create.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        self.queue = sysl.dispatch_queue_create(b"orbit.treewatch", None)
        self.streams: dict[int, tuple[_Root, object]] = {}  # stream → (root, its callback: kept alive)

    def add(self, r: _Root) -> bool:
        def cb(stream, _info, n, paths, flags, _ids):
            got = self.streams.get(stream)
            if not got:
                return
            arr = ctypes.cast(paths, ctypes.POINTER(ctypes.c_char_p))
            for i in range(n):
                f = flags[i]
                p = (arr[i] or b"").decode("utf-8", "replace")
                if f & (self.MUST_SCAN | self.USER_DROPPED | self.KERNEL_DROPPED | self.ROOT_CHANGED):
                    p = got[0].base  # (too much to name, or the folder itself moved: all of it)
                self.changed(got[0], p)
        c = self.CB(cb)
        s = self.cf.CFStringCreateWithCString(None, r.base.encode(), 0x08000100)
        arr = (ctypes.c_void_p * 1)(s)
        paths = self.cf.CFArrayCreate(None, arr, 1, self.array_cbs)
        stream = self.cs.FSEventStreamCreate(None, c, None, paths, self.SINCE_NOW, 0.1, self.NO_DEFER | self.WATCH_ROOT)
        self.cf.CFRelease(paths)
        self.cf.CFRelease(s)
        if not stream:
            return False
        self.streams[stream] = (r, c)
        self.cs.FSEventStreamSetDispatchQueue(stream, self.queue)
        if not self.cs.FSEventStreamStart(stream):
            self.streams.pop(stream, None)
            self.cs.FSEventStreamInvalidate(stream)
            self.cs.FSEventStreamRelease(stream)
            return False
        r.handle = stream
        return True

    def remove(self, r: _Root) -> None:
        stream = r.handle
        if stream and self.streams.pop(stream, None):
            self.cs.FSEventStreamStop(stream)
            self.cs.FSEventStreamInvalidate(stream)
            self.cs.FSEventStreamRelease(stream)
        r.handle = None


# ---------------------------------------------------------------------- Linux: inotify
class _Inotify:
    """One inotify instance, a watch on each directory of each folder's tree, read by one thread."""
    CREATE, DELETE, MOVED_FROM, MOVED_TO, DELETE_SELF, MOVE_SELF = 0x100, 0x200, 0x40, 0x80, 0x400, 0x800
    ONLYDIR, OVERFLOW, IGNORED = 0x01000000, 0x4000, 0x8000
    MASK = CREATE | DELETE | MOVED_FROM | MOVED_TO | DELETE_SELF | MOVE_SELF | ONLYDIR

    def __init__(self, changed):
        self.changed = changed
        self.libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
        self.libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.lock = threading.Lock()
        self.wds: dict[int, set[_Root]] = {}  # watch → the folders it is in
        threading.Thread(target=self._read, daemon=True, name="treewatch-inotify").start()

    def add(self, r: _Root) -> bool:
        r.handle = {}  # rel → wd
        return self.sync(r)

    def sync(self, r: _Root) -> bool:
        """r's watches made to follow its directories; False: out of watches."""
        want = r.dirs | {""}
        have: dict[str, int] = r.handle
        with self.lock:
            for rel in [x for x in have if x not in want]:
                self._drop(r, have.pop(rel))
            for rel in want - set(have):
                wd = self.libc.inotify_add_watch(self.fd, os.path.join(r.base, rel).encode() if rel else r.base.encode(), self.MASK)
                if wd < 0:
                    if ctypes.get_errno() == 28:  # ENOSPC: out of watches
                        return False
                    continue  # (gone meanwhile)
                have[rel] = wd
                self.wds.setdefault(wd, set()).add(r)
        return True

    def _drop(self, r: _Root, wd: int) -> None:
        rs = self.wds.get(wd)
        if rs is None:
            return
        rs.discard(r)
        if not rs:
            self.wds.pop(wd, None)
            self.libc.inotify_rm_watch(self.fd, wd)

    def remove(self, r: _Root) -> None:
        with self.lock:
            for wd in list((r.handle or {}).values()):
                self._drop(r, wd)
        r.handle = None

    def _read(self) -> None:
        while True:
            try:
                select.select([self.fd], [], [])
                buf = os.read(self.fd, 1 << 16)
            except BlockingIOError:
                continue
            except OSError:
                return
            hit: set[_Root] = set()
            off = 0
            while off + 16 <= len(buf):
                wd, mask, _cookie, n = struct.unpack_from("iIII", buf, off)
                off += 16 + n
                if mask & self.IGNORED:
                    continue
                with self.lock:
                    if mask & self.OVERFLOW:
                        for rs in self.wds.values():
                            hit |= rs
                    else:
                        hit |= self.wds.get(wd, set())
            if hit:
                self.changed(list(hit))
