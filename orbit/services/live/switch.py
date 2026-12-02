"""Switching a call's bound session (builddoc/gpt-live.md §13): the words that ask for it, the sessions a spoken name
may mean, the answer to "switch to X?", and the texts the voice gets when it switches.

GPT Live cannot switch: told to, it delegates the user's words, and Orbit reads them here. A hot switch keeps the call
(appends: a handover, the new session's own voice instructions, its state); a transfer ends it and the page starts a
new call with the other session at once, its startup input carrying the last call's latest turns.
"""

from __future__ import annotations

import difflib
import re

HOT, COLD = "hot", "cold"
MATCH_MIN = 0.6  # similarity of a spoken name to a session's name, at least
CLOSE = 0.08  # two matches this close: the user is asked which
CONFIRM_S = 20.0  # the question "switch to X?" waits this long for an answer
HOT_MAX = 3  # the third switch in a call is a transfer (appends pile up; the old rules are only overruled in words)
INSTR_MAX = 6000  # appended instruction tokens in a call past which a switch is a transfer
RATIO_MAX = 0.6  # the call's context usage_ratio past which a switch is a transfer
CARRY_TOKENS = 1200  # the last call's turns a transfer carries into the new call
CARRY_CHARS = 1500  # the call's turns before the switch that go with the first request to the new session
CARRY_TTL_S = 120.0

# A switch verb, then the name. Transfer verbs first: "转接到" also contains "接到".
COLD_VERBS = r"(?:转接到|转接给|转接|转给|新开一通(?:电话|语音)?(?:给|到|找)?|另起一个语音(?:agent)?(?:给|到|找)?|重新打一通(?:给|到)?" \
             r"|transfer(?:\s+me)?\s+to|new\s+call\s+(?:with|to)|start\s+a\s+new\s+call\s+(?:with|to))"
HOT_VERBS = r"(?:切换到|切到|切去|换到|换成|转到|switch(?:\s+over)?\s+to|talk\s+to|go\s+to|connect\s+(?:me\s+)?to)"
LEAD = r"^\s*(?:(?:那|好|好的|嗯|呃|ok|okay|please|请|麻烦|帮我|你|我们|我要|我想|现在|先)[\s,，、]*)*"
TAIL = r"[\s,，。.!！?？]*(?:吧|了|一下|那个会话|这个会话|会话|session|please|谢谢|thanks)?[\s,，。.!！?？]*$"
SWITCH_RE = re.compile(LEAD + r"(?P<verb>" + COLD_VERBS + "|" + HOT_VERBS + r")\s*(?:session\s+|会话\s*)?(?P<name>.+?)" + TAIL, re.I)
COLD_RE = re.compile(COLD_VERBS, re.I)

YES = ("对", "是", "是的", "好", "好的", "可以", "行", "嗯", "确认", "切吧", "切", "转吧", "没错", "对的", "yes", "yeah", "yep",
       "sure", "ok", "okay", "correct", "right", "doit", "goahead")
NO_HEADS = ("不", "别", "先别", "算了", "取消", "no", "nope", "cancel", "nevermind", "dont", "wait")
FILL = ("吧", "呀", "啊", "了", "的", "嗯", "呃", "please", "thanks", "谢谢", "就", "那", "切过去", "过去")

CN_DIGITS = {"零": "0", "〇": "0", "一": "1", "二": "2", "两": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7",
             "八": "8", "九": "9"}
EN_DIGITS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
             "eight": "8", "nine": "9", "ten": "10"}


def last_part(words: str) -> str:
    """The last sentence of the words. A request takes every word since the last one, so a question the voice answered
    itself comes along ("Which session are you on now? Transfer me to alpha", a real call): the switch is the last."""
    parts = [p for p in re.split(r"(?<=[?？!！。.])\s*", (words or "").strip()) if p.strip()]
    return parts[-1].strip() if parts else ""


def switch_words(words: str) -> tuple[str, str] | None:
    """(mode, the name said) when the words are only a switch: a verb and a name ("切到 gammarc2", "transfer me to the
    trainer"), or end with one (its last sentence); else None. A long sentence is a task, not a switch."""
    whole = _switch_words(words)
    if whole is not None:
        return whole
    last = last_part(words)
    return _switch_words(last) if last and last != (words or "").strip() else None


def _switch_words(words: str) -> tuple[str, str] | None:
    w = (words or "").strip()
    if not w or len(w) > 60:
        return None
    m = SWITCH_RE.match(w)
    if not m:
        return None
    name = re.sub(r"^(?:the|那个|这个)\s*", "", m.group("name").strip(" ,，。.!！?？"), flags=re.I)
    if not name or len(name) > 40:
        return None
    return (COLD if COLD_RE.fullmatch(m.group("verb").strip()) else HOT), name


def norm(text: str) -> str:
    """A name as compared: lower case, number words as digits, no spaces or punctuation."""
    t = (text or "").lower()
    t = re.sub(r"\b(" + "|".join(EN_DIGITS) + r")\b", lambda m: EN_DIGITS[m.group(1)], t)
    t = "".join(CN_DIGITS.get(ch, ch) for ch in t)
    return re.sub(r"[\s\W_]+", "", t)


def candidates(desk) -> list[dict]:
    """Every session this server reaches: {sid, name, machine (its label, "" here), harness}."""
    out = [{"sid": s["id"], "name": s.get("name") or "", "machine": "", "harness": s.get("harness") or ""}
           for s in desk.list()]
    fed = getattr(desk, "federation", None)
    if fed is not None:
        from orbit.machines import federation
        for s in fed.list():
            sp = federation.split(str(s.get("id") or ""))
            if sp:
                out.append({"sid": s["id"], "name": s.get("name") or "", "machine": fed.label(sp[0]) or sp[0],
                            "harness": s.get("harness") or ""})
    return [c for c in out if c["name"]]


def score(said: str, name: str) -> float:
    a, b = norm(said), norm(name)
    if not a or not b:
        return 0.0
    if a == b or (len(b) >= 3 and b in a):
        return 1.0
    part = "".join(re.findall(r"[a-z0-9]+", a))  # ("伽马 rc2": the recognizer wrote part of the name in Chinese)
    r = difflib.SequenceMatcher(None, a, b).ratio()
    return max(r, 0.85) if len(part) >= 3 and part != a and part in b else r


def match(said: str, cands: list[dict]) -> list[tuple[float, dict]]:
    """The sessions the spoken name may mean, best first (score ≥ MATCH_MIN). A machine named in the words
    ("macbook 上的 gammarc2", "gammarc2 on betsy") narrows them to that machine's."""
    s = said
    machines = {c["machine"] for c in cands if c["machine"]}
    named = next((m for m in sorted(machines, key=len, reverse=True) if norm(m) and norm(m) in norm(s)), None)
    if named:
        s = re.sub(re.escape(named), " ", s, flags=re.I)
        s = re.sub(r"(上的|上面的|那台的|的|\bon\b|\bat\b)", " ", s)
    out = []
    for c in cands:
        if named and c["machine"] != named:
            continue
        sc = max(score(s, c["name"]), score(said, f'{c["machine"]}{c["name"]}') if c["machine"] else 0.0)
        if sc >= MATCH_MIN:
            out.append((sc, c))
    return sorted(out, key=lambda x: -x[0])


def yes_no(words: str) -> bool | None:
    """The answer to "switch to X?": True, False, or None (something else); the last sentence counts when the whole
    is more (words the voice answered itself came along)."""
    whole = _yes_no(words)
    if whole is not None:
        return whole
    last = last_part(words)
    return _yes_no(last) if last and last != (words or "").strip() else None


def _yes_no(words: str) -> bool | None:
    w = norm(words)
    if not w or len(w) > 16:
        return None
    w = re.sub(r"^(?:嗯|呃|啊|那)+", "", w)
    if w.startswith(NO_HEADS):
        return False
    for t in sorted(FILL, key=len, reverse=True):
        w = w.replace(norm(t), "")
    if not w:
        return None
    yes = {norm(y) for y in YES}
    rest = w
    for y in sorted(yes, key=len, reverse=True):
        rest = rest.replace(y, "")
    return True if not rest else None


def describe(c: dict) -> str:
    """How the voice names a session when it asks: "gammarc2" (Claude Code, on macbook)."""
    from orbit.desk.session import DRIVERS
    label = getattr(DRIVERS.get(c.get("harness")), "label", c.get("harness") or "")
    bits = [b for b in (label, f'on {c["machine"]}' if c.get("machine") else "") if b]
    return f'"{c["name"]}"' + (f' ({", ".join(bits)})' if bits else "")


def handover(old: str, info: dict, machine: str = "") -> str:
    """The instructions appended at a hot switch: the new backend, and what of the old no longer holds."""
    from orbit.desk.session import DRIVERS
    label = getattr(DRIVERS.get(info.get("harness")), "label", info.get("harness") or "")
    where = f", on the machine {machine}" if machine else ""
    return (f'Handover (the user switched sessions in this call): from now on your backend is the agent session '
            f'"{info.get("name")}" ({label}, folder {info.get("cwd")}{where}). Everything said above about the session '
            f'"{old}" now applies to "{info.get("name")}" instead: speak of its work as yours, delegate to it. Session '
            f'instructions given for "{old}" no longer apply; Orbit\'s rules above still do. Earlier results in this call '
            f'came from "{old}"; requests it is still running are reported when they end, said to be from "{old}".')


def carry_turns(turns: list[tuple[str, int, str]], limit_chars: int) -> str:
    """The call's latest turns, as lines "You: …" / "Voice: …", newest kept, within limit_chars."""
    lines: list[str] = []
    total = 0
    for who, _start, text in reversed(turns):
        line = f'{"You" if who == "user" else "Voice"}: {" ".join(text.split())}'
        if total + len(line) > limit_chars:
            if not lines:
                lines.append(line[-limit_chars:])
            break
        lines.append(line)
        total += len(line) + 1
    return "\n".join(reversed(lines))
