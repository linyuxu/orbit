"""Ask Anywhere, in a Markdown file (web/src/asides.js): the answer written into the file, under the text asked about.

Asked, the page puts a placeholder callout under that paragraph and saves the file:

    > [!question] why rank-IC? · [#…](orbit://aside/AID)
    > *Answering…*

A follow-up goes in the same callout, after the answer (one card, its thread, as an answer's aside):

    >
    > **Follow-up:** and plain IC? · [#…](orbit://aside/AID2)
    > *Answering…*

The request's origin is {kind: "aside", id: AID, path, lines, quote, …}. When it ends (whichever server runs its session:
here, or another machine's, its card comes here as every card does), this server writes the answer in: the title's
link becomes the request's (`[#12](orbit://session/SID#12)`; a callout's head: folded, `[!question]-`; a follow-up's line:
only its link), the "*Answering…*" line the answer, each line quoted.
It writes the file on disk (a file of this machine) and tells every page (`aside_write`), whose editor with that file
open makes the same change in what it holds, so nothing typed meanwhile is lost and no conflict is seen. A placeholder
no longer in the file (deleted): nothing is written; the answer stays the session's (its folded line).
"""

from __future__ import annotations

import re
import threading
from typing import Any

from orbit.workspace import files

FINAL = ("completed", "error", "cancelled")
MARK = "orbit://aside/"
WAITING = "> *Answering…*"


def title_line(question: str, sid: str, cid: Any) -> str:
    q = " ".join(str(question).split())[:200]
    return f"> [!question]- {q} · [#{cid}](orbit://session/{sid}#{cid})"  # ("-": folded once answered)


def link(sid: str, cid: Any) -> str:
    return f"[#{cid}](orbit://session/{sid}#{cid})"


def placed(line: str, aid: str, title: str, new_link: str) -> str:
    """The placeholder's line answered: a callout's head is the title; a follow-up's line in one keeps its words, its
    link the request's."""
    if re.match(r"^>[ \t]?\[!", line):
        return title
    return line.replace(f"[#…]({MARK}{aid})", new_link)


def body_lines(c: dict) -> list[str]:
    state = c.get("state")
    if state == "completed":
        text = str(c.get("answer") or "").strip() or "*(no answer)*"
    elif state == "cancelled":
        text = "*Stopped.*"
    else:
        text = f"*Error: {str(c.get('error') or 'the request failed').strip()}*"
    return [("> " + ln) if ln.strip() else ">" for ln in text.split("\n")]


def apply(text: str, aid: str, title: str, body: list[str], new_link: str = "") -> str | None:
    """The file's text with the answer in: its placeholder's title replaced, its "*Answering…*" line the answer (or, that
    line edited away, the answer after the callout's last line). None: no placeholder for that aside."""
    lines = text.split("\n")
    i = next((k for k, ln in enumerate(lines) if MARK + aid + ")" in ln), None)
    if i is None:
        return None
    lines[i] = placed(lines[i], aid, title, new_link) if new_link else title
    j = i + 1
    while j < len(lines) and lines[j].startswith(">"):
        if lines[j].strip() == WAITING:
            lines[j:j + 1] = body
            return "\n".join(lines)
        j += 1
    lines[j:j] = body
    return "\n".join(lines)


class AsideFiles:
    """Desk mixin: a card that ends, asked in place in a file, writes its answer there (once)."""

    def _aside_init(self) -> None:
        self._aside_done: set[tuple[str, Any]] = set()
        self._aside_lock = threading.Lock()

    def aside_card(self, c: dict) -> None:
        o = c.get("origin") or {}
        if o.get("kind") != "aside" or not o.get("path") or c.get("state") not in FINAL:
            return
        key = (str(c.get("sid")), c.get("id"))
        with self._aside_lock:
            if key in self._aside_done:
                return
            self._aside_done.add(key)
        threading.Thread(target=self._aside_write, args=(dict(c),), daemon=True).start()

    def _aside_write(self, c: dict) -> None:
        o = c["origin"]
        path, aid = str(o["path"]), str(o.get("id") or "")
        title, body = title_line(o.get("ask") or c.get("text") or "", str(c["sid"]), c["id"]), body_lines(c)
        lk = link(str(c["sid"]), c["id"])
        ev: dict[str, Any] = {"t": "aside_write", "path": path, "aid": aid, "title": title, "link": lk, "body": body}
        local = path
        if path.startswith("/@"):  # another machine's file: its pages' editors write it (through this server)
            from orbit.machines.federation import origin
            mine = f"/@{origin()}/"
            local = path[len(mine) - 1:] if path.startswith(mine) else ""
        if local:
            try:
                f = files.read(local)
                new = apply(f.get("text") or "", aid, title, body, lk) if f.get("kind") == "text" else None
                if new is not None:
                    r = files.save(local, new, f["hash"])
                    ev.update(old_hash=f["hash"], hash=r["hash"], mtime=r["mtime"], size=r["size"])
            except (OSError, ValueError, files.Conflict):
                pass  # (not written here: an open editor still takes it, from the event)
        self.broadcast(ev)


# ------------------------------------------------------------------ a PDF's or a page's notes: where its asides are kept
PDF_DIR = "PDF notes"
# Where the notes of each kind of document asked in go: a PDF's, an HTML page's (an agent's page, an .html file shown
# as a page). Two folders, one mechanism: a PDF's notes were in "PDF notes" before pages could be asked in.
NOTES_DIRS = {"pdf": PDF_DIR, "page": "Page notes", "session": "Session notes"}  # (session: notes on its answers)


def pdf_notes(source: str, title: str, create: bool, kind: str = "pdf") -> dict[str, Any]:
    """The notes of a PDF or a page (Ask Anywhere in it: its questions and answers, as callouts): <vault>/<its kind's
    folder>/<title>.md, the one whose "Source:" line is that document's address or path. Made (when create) with its
    title and source."""
    from orbit.workspace import notes
    src = " ".join(str(source).split())[:1000]
    if not src:
        raise ValueError("a document's source (its address or path)")
    if kind not in NOTES_DIRS:
        raise ValueError(f"no such kind of notes: {kind}")
    d = notes.root() / NOTES_DIRS[kind]
    if d.is_dir():
        for p in sorted(d.glob("*.md")):
            try:
                head = p.read_text(errors="replace").split("\n", 8)[:8]
            except OSError:
                continue
            if f"Source: {src}" in head:
                return {"path": str(p), "text": p.read_text(errors="replace")}
    if not create:
        return {"path": "", "text": ""}
    name = " ".join(re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", str(title or "")).split())[:100].strip(" .") or {"pdf": "PDF", "page": "Page"}.get(kind, "Session")
    d.mkdir(parents=True, exist_ok=True)
    p, n = d / f"{name}.md", 2
    while p.exists():
        p, n = d / f"{name} {n}.md", n + 1
    text = f"# {' '.join(str(title or name).split())}\n\nSource: {src}\n"
    files.save(str(p), text, None)
    return {"path": str(p), "text": text}


def _notes_file(path: str):
    """A PDF's or a page's notes file (a Markdown file under one of NOTES_DIRS), else ValueError."""
    from orbit.workspace import notes
    p = files._abs(path)
    if p.suffix.lower() != ".md" or not any((notes.root() / d).resolve() in p.resolve().parents for d in NOTES_DIRS.values()):
        raise ValueError("not a PDF's or a page's notes")
    return p


def pdf_notes_remove(path: str, block: str) -> dict[str, Any]:
    """A callout taken out of a PDF's or a page's notes (a Note deleted, or turned into a question): its exact lines and
    the blank lines before it."""
    p = _notes_file(path)
    f = files.read(str(p))
    old, block = f.get("text") or "", str(block).strip("\n")
    i = old.find(block) if block else -1
    if i < 0:
        raise ValueError("that callout is not in the notes")
    j = i
    while j > 0 and old[j - 1] == "\n":
        j -= 1
    return files.save(str(p), old[:j] + old[i + len(block):], f["hash"])


def pdf_notes_append(path: str, text: str) -> dict[str, Any]:
    """A placeholder callout added at the end of a PDF's or a page's notes (a file under one of NOTES_DIRS only)."""
    p = _notes_file(path)
    f = files.read(str(p))
    old = f.get("text") or ""
    new = old.rstrip("\n") + "\n\n" + str(text).strip("\n") + "\n"
    return files.save(str(p), new, f["hash"])
