"""Bots: a folder's long-lived main session (docs/guide.md "Bots"). Its memory is in the folder, harness-neutral:

    AGENTS.md      its role (or CLAUDE.md, GEMINI.md; and those of the folders above, up to the git root): the user's
    MEMORY.md      long-term facts still true next week, dated, ≤ MEMORY_LINES lines
    HANDOFF.md     progress: Now / Next / Open, ≤ HANDOFF_LINES lines, rewritten whole (a second bot in the folder:
                   HANDOFF.<its name>.md)

These three are every bot's. A bot whose AGENTS.md keeps records of its own (a teacher's student notes, lesson reports)
keeps them there, in their own form; MEMORY.md and the handoff point to them (a path) and do not copy them: a fact lives
in one place.

Orbit does the rest itself (no harness hooks):
    injection      the bot's next request after its process started (new, resumed, the server restarted), its
                   conversation was compacted, or the harness switched carries the discipline and both files
                   ([orbit-memory] … [/orbit-memory], stripped from the card and from history); a regular session in a
                   bot's folder gets MEMORY.md read-only at its first request
    checkpoint     an Orbit-initiated request (card kind "checkpoint", drawn folded): idle ≥ CKPT_SETTLE_S with
                   ≥ CKPT_TOKENS new context (not right after the turn: a lesson or a conversation going on is not
                   held up), idle ≥ CKPT_IDLE_S with ≥ CKPT_MIN new, before a /compact, a harness switch or a close
                   (waited for, CKPT_WAIT_S at most), and right after a turn near the model's window (CKPT_WINDOW)

"New" is the context the bot's turns added since its last checkpoint (bot_state["new"]: the rises of `context`).
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from orbit.desk.session import ACTIVE, ORIGINS_KEPT, Session, handoff_file
from orbit.drivers.base import MEM_CLOSE, MEM_OPEN

MEMORY_FILE = "MEMORY.md"
MEMORY_LINES = 200  # MEMORY.md's budget: over it, the injection asks to condense
HANDOFF_LINES = 15
CKPT_TOKENS = 50_000  # (a) new context since the last checkpoint that checkpoints once the bot settles ...
CKPT_SETTLE_S = 3 * 60  # ... idle this long (a reply within it goes first: no checkpoint between a lesson's turns)
CKPT_IDLE_S = 30 * 60  # (b) idle this long ...
CKPT_MIN = 1_000  # ... with this much new (also the least for (c) before a loss event and (d) near the window)
CKPT_WINDOW = 0.85  # (d) context at this share of the model's window (when the harness says it)
CKPT_WAIT_S = 120.0  # (c) a loss event waits this long for its checkpoint, then goes on
CKPT_FAILS = 3  # idle checkpoints that failed in a row: no more until one works
READ_MAX = 40_000  # characters of a memory file put in a request (the rest: read the file)
SOUL_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")  # the folder's instructions (the bot's role: the user's to write)

DISCIPLINE = ("You are this folder's long-lived bot. Long-term memory: MEMORY.md (write there when you learn something "
              "that will still be true next week; date each entry; prefer editing an entry over adding). Progress: "
              "{handoff} (Now / Next / Open, ≤15 lines, rewrite it whole when progress changes). Records your instructions "
              "(AGENTS.md) keep elsewhere stay there, in their own form: MEMORY.md and {handoff} point to them (a path) "
              "and don't copy them; a fact lives in one place. Disk wins over your context.")
READ_ONLY = ("This folder has a long-lived bot; its long-term memory is below, as context. Don't edit MEMORY.md or the "
             "handoff; report findings in your answer.")
CONDENSE = ("MEMORY.md has {n} lines, over its budget of 200: condense it now (merge entries, drop what is no longer "
            "true, keep the dates), before this request.")
CHECKPOINT = ("Checkpoint: is there anything since the last checkpoint that will still be true next week? Save it where "
              "it belongs: in the records your instructions keep, as they say; the rest in MEMORY.md (≤5 new lines, "
              "prefer editing, date each). Rewrite {handoff} (pointing to those records, not copying them). If nothing, "
              "reply exactly: nothing.")
CHECKPOINT_HEAD = "Checkpoint: is there anything since the last checkpoint"
SOUL_CHANGED = ("{name} ({whose}) changed since you read it; it now says the following, which replaces what you read "
                "before:")
SOUL_WHOSE = ("this folder's instructions: your role", "instructions from a folder above this one, which you follow too")
HEADERS = {MEMORY_FILE: "<!-- MEMORY.md: this folder's long-term facts (still true next week), one dated entry each, ≤200 lines. -->\n",
           "handoff": "<!-- {name}: progress (Now / Next / Open), ≤15 lines, rewritten whole. -->\n"}


def is_checkpoint(text: str) -> bool:
    return (text or "").startswith(CHECKPOINT_HEAD)


def checkpoint_outcome(c: dict) -> str:
    """"nothing" (it said so), "saved" (anything else, done), "failed"; "" while it runs."""
    if c.get("state") in ("error", "cancelled", "paused"):
        return "failed"
    if c.get("state") != "completed":
        return ""
    return "nothing" if (c.get("answer") or "").strip().strip(".").strip().lower() == "nothing" else "saved"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]


def soul_dirs(cwd: str) -> list[Path]:
    """The folders whose instructions a harness loads for this one: it, and those above it up to its git root (Claude
    Code reads every CLAUDE.md above, Codex the AGENTS.md from the git root down). Outside a repository: it alone."""
    here = Path(os.path.realpath(cwd))
    up = [here, *here.parents]
    root = next((i for i, d in enumerate(up) if (d / ".git").exists()), None)
    return up[:root + 1] if root is not None else [here]


def soul_files(cwd: str) -> list[Path]:
    """The instructions files for this folder, nearest first, each once (CLAUDE.md a link to AGENTS.md: AGENTS.md once)."""
    out, seen = [], set()
    for d in soul_dirs(cwd):
        for n in SOUL_FILES:
            p = d / n
            try:
                real = os.path.realpath(p)
                if p.is_file() and real not in seen:
                    seen.add(real); out.append(p)
            except OSError:
                pass
    return out


def soul_name(cwd: str, p: Path) -> str:
    """An instructions file as its bot is told of it: AGENTS.md, ../AGENTS.md, ../../CLAUDE.md."""
    return os.path.relpath(p, os.path.realpath(cwd))


def soul_sig(cwd: str) -> dict[str, float]:
    """Each instructions file's name (soul_name) → its mtime (absent: not there)."""
    sig = {}
    for p in soul_files(cwd):
        try:
            sig[soul_name(cwd, p)] = p.stat().st_mtime
        except OSError:
            pass
    return sig


def _read(path: Path) -> tuple[str, int]:
    """A memory file's text for a request (cut at READ_MAX) and its line count; ("", 0) when absent."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return "", 0
    n = len(text.splitlines())
    if len(text) > READ_MAX:
        text = text[:READ_MAX] + f"\n…(cut: read {path.name} for the rest)"
    return text.replace(MEM_CLOSE, "[/orbit-memory ]").strip(), n  # (the block's end only where Orbit put it)


class Bots:
    """Desk methods: bot sessions: the flag, their files, the memory injected, checkpoints."""

    # ------------------------------------------------------------------ the flag and the files
    def bot_files(self, s: Session) -> tuple[Path, Path]:
        return Path(s.cwd) / MEMORY_FILE, Path(s.cwd) / handoff_file(s.bot_name)

    def folder_bots(self, cwd: str, but: str = "") -> list[Session]:
        """The open bots working in this folder (but that one)."""
        real = os.path.realpath(cwd)
        return [x for x in self.sessions.values() if x.bot and not x.closed and x.id != but
                and os.path.realpath(x.cwd) == real]

    def set_bot(self, s: Session, on: bool) -> None:
        """Make a session the folder's bot (its files made when absent), or an ordinary session again (files kept)."""
        with self.lock:
            if on == s.bot:
                return
            if on:
                taken = {x.bot_name for x in self.folder_bots(s.cwd, but=s.id)}
                name = ""
                if "" in taken:  # a second bot in the folder (allowed, not advised): a handoff of its own
                    base = slug(s.name) or s.id[:8]
                    name, k = base, 2
                    while name in taken:
                        name, k = f"{base}-{k}", k + 1
                s.bot, s.bot_name = True, name
                # What it knows so far counts as new: its first checkpoint keeps it.
                s.bot_state = {"new": int(s.context or 0), "ctx": int(s.context or 0), "at": time.time()}
                s.memory_pending = True  # its next request learns it is the bot
            else:
                s.bot, s.bot_name, s.bot_state = False, "", {}
        if on:
            self.ensure_bot_files(s)

    def ensure_bot_files(self, s: Session) -> list[str]:
        """MEMORY.md and the handoff file, each with a one-line header, where absent. Never an existing file touched
        (made with O_EXCL: one written meanwhile by someone else stays theirs). The files made."""
        made = []
        mem, ho = self.bot_files(s)
        for path, head in ((mem, HEADERS[MEMORY_FILE]), (ho, HEADERS["handoff"].format(name=ho.name))):
            try:
                with open(path, "x", encoding="utf-8") as f:
                    f.write(head)
                made.append(path.name)
            except FileExistsError:
                pass
            except OSError as e:
                print(f"orbit: {s.name}: {path}: {e.strerror}", flush=True)
        return made

    # ------------------------------------------------------------------ injection
    def _memory_block(self, s: Session, card: dict) -> str:
        """What goes before this request: a bot's discipline and memory, once after its process started or its
        conversation was compacted; a regular session's first request in a bot's folder, MEMORY.md read-only. The card
        is marked (its text stays the user's)."""
        if s.fleet:
            return ""
        soul = self._soul_changed(s) if s.bot else []
        if not s.memory_pending:
            if not soul:
                return ""
            card["memory"] = "soul"
            s.memory_marks[str(card["id"])] = "soul"
            return MEM_OPEN + "\n" + "\n\n".join(soul) + "\n" + MEM_CLOSE
        s.memory_pending = False
        mem, ho = self.bot_files(s)
        if s.bot:
            self.ensure_bot_files(s)  # (deleted meanwhile: there again, empty)
            mtext, n = _read(mem)
            htext, _ = _read(ho)
            parts = [DISCIPLINE.format(handoff=ho.name),
                     f"{MEMORY_FILE} ({n} line{'' if n == 1 else 's'}):\n{mtext or '(empty)'}", f"{ho.name}:\n{htext or '(empty)'}"]
            if n > MEMORY_LINES:
                parts.append(CONDENSE.format(n=n))
            parts += soul
            kind = "bot"
        else:
            if not self.folder_bots(s.cwd, but=s.id):
                return ""
            mtext, _ = _read(mem)
            if not mtext:
                return ""
            parts, kind = [READ_ONLY, f"{MEMORY_FILE}:\n{mtext}"], "read"
        card["memory"] = kind
        s.memory_marks[str(card["id"])] = kind
        while len(s.memory_marks) > ORIGINS_KEPT:
            s.memory_marks.pop(next(iter(s.memory_marks)))
        return MEM_OPEN + "\n" + "\n\n".join(parts) + "\n" + MEM_CLOSE

    def _soul_changed(self, s: Session) -> list[str]:
        """The folder's instructions (AGENTS.md, CLAUDE.md …) that changed since this bot read them: their text, to go
        with its request. A harness reads them when its process starts and not again (Claude Code: an edit while it runs
        is not seen, 2026-12-30), so an edit made while the bot was idle (the user's editor, another session) is given
        to it at its next request. What changed during its own turn it made or saw (bot_state["soul"] taken at the turn's
        end); after its process started the harness read them itself (no "soul" yet: taken now, nothing sent)."""
        st, now = s.bot_state, soul_sig(s.cwd)
        before = st.get("soul")
        st["soul"] = now
        if before is None:
            return []
        out = []
        for name in [*now, *(n for n in before if n not in now)]:  # (nearest first, then the removed)
            if before.get(name) == now.get(name):
                continue
            whose = SOUL_WHOSE[name.startswith("..")]
            if name not in now:
                where = "a folder above's" if name.startswith("..") else "this folder's"
                out.append(f"{name} ({where} instructions) was removed: what it said no longer applies.")
                continue
            text, _ = _read(Path(os.path.realpath(s.cwd)) / name)
            out.append(SOUL_CHANGED.format(name=name, whose=whose) + "\n" + (text or "(empty)"))
        return out

    # ------------------------------------------------------------------ what the driver reports
    def _bot_usage(self, s: Session) -> None:
        """Context rose: the rise is new (not during a checkpoint: what it says there is saved)."""
        st = s.bot_state
        ctx = int(s.context or 0)
        cur = s.current()
        if ctx > st.get("ctx", 0) and not (cur is not None and cur.get("kind") == "checkpoint"):
            st["new"] = st.get("new", 0) + ctx - st.get("ctx", 0)
        st["ctx"] = ctx
        if s.window and ctx < CKPT_WINDOW * s.window:
            st.pop("near", None)

    def _bot_compacted(self, s: Session) -> None:
        st = s.bot_state
        st["ctx"] = int(s.context or 0) if s.context else 0
        st.pop("near", None)
        s.memory_pending = True  # (the compaction summary drops what it wrote: the files again)

    def _bot_turn_ended(self, s: Session, c: dict) -> None:
        """A turn of a bot ended (under the desk's lock). A checkpoint: done, nothing new. Another: (a) and (d)."""
        st, now = s.bot_state, time.time()
        if "soul" in st:
            st["soul"] = soul_sig(s.cwd)  # (changed in its own turn: its doing, or seen by it)
        if c.get("kind") == "checkpoint":
            out = checkpoint_outcome(c)
            c.setdefault("checkpoint", {})["outcome"] = out
            st["at"] = now
            if out in ("saved", "nothing"):
                st.update(new=0, ckpt=now, fails=0)
            elif out == "failed":
                st["fails"] = st.get("fails", 0) + 1
            return
        if c.get("state") == "paused" and "retrying in" in (c.get("error") or ""):
            return
        st["at"] = now
        if not s.bot or s.closing or self.stopping_all or c.get("state") == "cancelled":  # (stopped: no turn of Orbit's right after)
            return
        new = st.get("new", 0)
        # (a) ≥ CKPT_TOKENS new waits for the bot to settle (bots_tick); near the window it cannot wait: a compaction
        # may come with the next turn
        if s.window and s.context >= CKPT_WINDOW * s.window and new >= CKPT_MIN and not st.get("near"):
            st["near"] = True
            try:
                self.checkpoint(s, "window")
            except Exception as e:  # noqa: BLE001 - the turn's own end goes on
                print(f"orbit: {s.name}: checkpoint: {type(e).__name__}: {e}", flush=True)

    # ------------------------------------------------------------------ checkpoints
    def bot_has_new(self, s: Session) -> bool:
        return s.bot and s.bot_state.get("new", 0) >= CKPT_MIN

    def checkpoint(self, s: Session, why: str) -> dict | None:
        """Queue a checkpoint for this bot (behind what runs and waits): the card, or the one already waiting."""
        if not s.bot:
            return None
        with self.lock:
            had = next((c for c in s.cards if c.get("kind") == "checkpoint" and (c["state"] == "queued" or c["state"] in ACTIVE)), None)
            if had is not None:
                return dict(had)
        _, ho = self.bot_files(s)
        return self.send(s.id, CHECKPOINT.format(handoff=ho.name), extra={"kind": "checkpoint", "checkpoint": {"why": why}})

    def checkpoint_then(self, s: Session, why: str, then, wait: float | None = None) -> dict | None:
        """(c) A loss event: the checkpoint first (when there is something new), then `then()` once it ended (or after
        CKPT_WAIT_S), on a thread. None: nothing to save, `then` is the caller's to run now."""
        if not self.bot_has_new(s) or self.stopping_all:
            return None
        c = self.checkpoint(s, why)
        if c is None:
            return None

        def run() -> None:
            try:
                self.wait_card(s.id, c["id"], CKPT_WAIT_S if wait is None else wait)
            except KeyError:
                pass
            then()
        threading.Thread(target=run, daemon=True, name=f"orbit-checkpoint-{s.id[:8]}").start()
        return c

    def bots_tick(self, now: float | None = None) -> list[str]:
        """The server's tick (the scheduler's loop): each bot idle ≥ CKPT_SETTLE_S with ≥ CKPT_TOKENS new (a), or idle
        ≥ CKPT_IDLE_S with ≥ CKPT_MIN new (b), checkpoints once (new is 0 after: idle for days, no more). The bots
        checkpointed."""
        now = time.time() if now is None else now
        out = []
        idle_for = lambda new: CKPT_SETTLE_S if new >= CKPT_TOKENS else CKPT_IDLE_S
        with self.lock:
            due = [s for s in self.sessions.values()
                   if s.bot and not s.closed and not s.closing and not s.catching_up and s.bot_state.get("new", 0) >= CKPT_MIN
                   and s.bot_state.get("fails", 0) < CKPT_FAILS
                   and now - s.bot_state.get("at", now) >= idle_for(s.bot_state.get("new", 0))
                   and not any(c["state"] == "queued" or c["state"] in ACTIVE for c in s.cards)]
        if self.stopping_all or self.hs_restarting:
            return out
        for s in due:
            try:
                if self.checkpoint(s, "tokens" if s.bot_state.get("new", 0) >= CKPT_TOKENS else "idle"):
                    out.append(s.id)
            except Exception as e:  # noqa: BLE001 - one bot must not stop the others
                print(f"orbit: {s.name}: checkpoint: {type(e).__name__}: {e}", flush=True)
        return out
