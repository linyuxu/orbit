"""A GPT Live call (builddoc/gpt-live.md), one at a time per server.

The page sends its SDP offer; this server creates the Live session with POST /v1/live/sessions (the key never leaves
it), hands the SDP answer back, and attaches the sideband websocket (/v1/live/sessions/{id}/attach). Everything else
happens there: transcripts (kept by start_ms), delegations (a request in the bound Orbit session, sent once), the
session's state (silent snapshots when it changes), each request's result (one commentary, held while the user
talks), standby, hang-up (session.close, then the transcript as a note card). Each stage is logged with its time and
ids in <state>/live/<call>.jsonl (never the key, never audio).
"""

from __future__ import annotations

import array
import base64
import collections
import copy
import json
import queue
import re
import struct
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from orbit.services import keys
from orbit.services.live import config
from orbit.services.live import switch
from orbit.services.live import ws as wsock

IDLE_FILLERS = {"嗯", "啊", "呃", "哦", "噢", "唔", "哈", "诶", "欸", "额", "um", "uh", "uhm", "hmm", "hm", "mm", "mhm",
                "ah", "oh", "er", "eh", "huh"}  # (alone, they say nothing: the idle clock goes on)
CONT_WAIT_S = 6  # a card a steer ended with no answer: how long its continuation (an auto card) may take to start
ACK_DELAY_MS = 800  # time to cancel the automatic spoken acknowledgement with an empty thinking append (§5)
GRACE_S = 0.4  # after a delegation, late transcript fragments still join its request
# GPT Live delegates on its own (no turn-detection setting) and often while the user is still talking: in 258 real
# delegations the pause before it had a median of 200 ms, and in 67 the user went on within 2 s (the rest of the
# sentence became a second request). So a request waits for the user to finish: until no fragment of theirs came for
# the turn pause (Settings → Voice, live_turn_pause: 1.5 s; fragments arrive every ~200 ms while someone talks), at
# most TURN_WAIT_S; their words up to then (a run of fragments with no gap over that pause after the delegation's
# offset) are its words, and a delegation GPT Live makes meanwhile joins it (the request is answered once, for the
# latest).
TURN_WAIT_S = 8.0
HANG_UP_WAIT_S = 6.0  # the voice's goodbye, at most this long, before Orbit hangs up when the user asked
SWITCH_HEARD_WAIT_S = 2.5  # a switch in the user's turn waits this long for the voice's delegation, then Orbit runs it
SPEAKING_HOLD_S = 1.2  # "speaking" this long after the last fragment of the voice's speech
SNAP_AFTER_SAY_S = 4.0  # a state snapshot waits this long after the voice was asked to speak
MIRROR_BEAT_S = 5.0  # a call held for another machine's session tells it it runs at least this often (the mirror)
OP_WAIT_S = 3.0  # how long a voice op for a call held elsewhere waits for that machine to say it took it
# The session's state, told silently (§6): changes within COALESCE_S go out as one snapshot; one that only moves the
# agent's step on, at most every STEP_EVERY_S (each append is a chance for the voice to speak: real calls answered a
# 10 s progress feed with "still working, one moment" 9 times in 13).
COALESCE_S, STEP_EVERY_S, SNAPSHOT_TOKENS = 2.0, 30.0, 150
# A result is never spoken over the user: it waits while a fragment of theirs came within USER_HOLD_S (they arrive
# every ~200 ms while someone talks), at most HOLD_MAX_S.
USER_HOLD_S, HOLD_MAX_S = 1.2, 8.0
QUEUE_REAL_S = 30.0  # a request waits "for real" (worth saying) when the one before it has run this long
SPEAK_TOKENS = {"brief": 100, "detailed": 200}  # the spoken part of a result: ~75 / ~150 English words
DETAIL_TOKENS = 300  # the next part of the answer, as silent context for follow-up questions
RECONNECT_BASE_S, RECONNECT_MAX_S, STABLE_S = 0.2, 5.0, 30.0  # sideband reattach backoff (as Codex)
ATTACH_GIVE_UP_S = 30.0  # never attached in this long: the call ends
CLOSE_WAIT_S = 5.0  # hang-up: wait this long for session.closed
# The watch's call (§12): the server holds the GPT Live session over its WebSocket transport, PCM 16-bit mono 24 kHz
# both ways; the watch talks to this server over plain HTTP (watchOS keeps low-level networking from most apps).
RATE = 24000
WS_START_WAIT_S = 15.0  # session.start → session.started, else the call does not start
UP_MAX_BYTES = RATE * 2  # an input_audio.append carries at most 1 s (a longer upload is cut into pieces)
GAP_FILL_S = 0.6  # no audio from the watch this long: silence goes in for it (the docs: keep input audio running)
QUIET_PEAK = 4  # an output chunk whose loudest sample is below this is silence: not sent to the watch (Bluetooth)
SINK_MAX = 400  # frames waiting for a slow watch (~40 s of speech); past it the oldest go
APPEND_TOKENS = 450  # an append may carry 500 tokens; a little room for the estimate
FINAL = ("completed", "error", "cancelled", "paused")
ACTIVE = ("thinking", "running")
# What the page's data channel may carry: transcripts and session state for its captions and button; it may send
# nothing (only this server delegates, adds context or closes the call).
PAGE_EVENTS = ("session.started", "session.input_transcript.delta", "session.output_transcript.delta",
               "session.paused", "session.resumed", "session.closed")
# "Take it back": the user's words are only that (a verb of withdrawing or stopping, and words naming the request):
# by what they name, the running request is stopped ("停止当前在跑的任务", "stop the running task") or a waiting one
# withdrawn ("撤回"); else the call's last request is withdrawn (not started) or stopped (running). Anything more
# ("cancel the nightly job", "stop the server") is a task for the agent.
TAKE_BACK_VERBS = ("撤回", "撤掉", "撤销", "收回", "取消", "不要了", "别做了", "不用做了", "不用了", "算了", "停掉", "停下来", "停下", "停止",
                   "cancel", "withdraw", "nevermind", "forgetit", "scratchthat", "stop", "drop")
TAKE_BACK_FILL = ("request", "请求", "任务", "那个", "这个", "刚才", "刚刚", "上一个", "前面", "之前", "那条", "这条", "的", "把", "将", "你",
                  "请", "麻烦", "先", "就", "那", "吧", "了", "掉", "一下", "它", "啊", "嗯", "呃", "好", "ok", "please", "that",
                  "the", "this", "it", "last", "one", "my", "just", "okay", "yes",
                  "运行中", "进行中", "当前", "现在", "正在", "在跑", "跑的", "运行", "在", "current", "running", "now", "task", "job")
RUNNING_WORDS = ("在跑", "正在", "当前", "运行", "进行中", "running", "current")  # words naming the running request
STOP_VERBS = ("停下来", "停下", "停止", "停掉", "stop")
WITHDRAW_VERBS = ("撤回", "收回", "撤销", "撤掉", "withdraw")
# "Put it in the running one": a waiting request moved into the running one (withdrawn, its words steered in).
MOVE_IN_VERBS = ("插进去", "放进去", "加进去", "放到当前任务里", "放到当前任务", "加到当前任务", "插到当前任务", "steeritin", "steerin",
                 "putitin", "addittotherunningone", "addittothecurrentone", "addittotherunningrequest", "addittotherunningtask")
# "Tell it, while it works: …": the words after a cue join the running request (any of the session's, if its agent
# takes additions mid-request).
STEER_CUE = re.compile(r"^\s*(?:(?:请|麻烦)?你?(?:插一句|插个话|补充一下|补充|告诉它|跟它说|顺便(?:跟它说|告诉它)?)"
                       r"|(?:please\s+)?(?:also\s+tell\s+it(?:\s+to)?|tell\s+it(?:\s+to)?|steer(?:\s+it)?"
                       r"|add\s+(?:this\s+)?to\s+the\s+(?:current|running)(?:\s+(?:one|request|task))?)\b)[\s,，:：、;；.。!！-]*", re.I)


# "Do this first": the running request stops (what waits behind it stays) and the words after (or before) the cue
# run at once, ahead of the queue.
URGENT_CUE = (r"(?:打断(?:一下|它|当前的?(?:任务|request)?)?|先(?:停下来?|停一下)?(?:做|处理|弄|干)这个|插队|优先(?:处理|做)?(?:这个)?"
              r"|马上(?:做|处理)(?:这个)?|立刻(?:做|处理)(?:这个)?|紧急|urgent(?:ly)?|do\s+this\s+first|interrupt(?:\s+it)?(?:\s+and)?"
              r"|stop\s+(?:it|that|what\s+you(?:'re|\s+are)\s+doing)\s+and)")
URGENT_HEAD = re.compile(r"^\s*(?:(?:请|麻烦)?你?)" + URGENT_CUE + r"[\s,，:：、;；.。!！-]+", re.I)  # (a pause after it: "优先级…" is no cue)
URGENT_TAIL = re.compile(r"[\s,，:：、;；.。!！-]*(?:请|麻烦)?你?" + URGENT_CUE + r"(?:吧|啊)?[\s,，.。!！]*$", re.I)


def urgent_words(words: str) -> str:
    """The words to run first when a cue says so ("打断一下，先把测试跑了" / "…，先做这个" / "do this first: …"), else ""."""
    w = words or ""
    m = URGENT_HEAD.match(w)
    rest = w[m.end():] if m and m.group(0).strip() else ""
    if not rest:
        t = URGENT_TAIL.search(w)
        rest = w[:t.start()] if t and t.group(0).strip() else ""
    rest = rest.strip()
    return rest if len(_norm(rest)) >= 2 else ""  # (a cue with nothing to do is no request)


def _norm(words: str) -> str:
    return re.sub(r"[\s\W_]+", "", (words or "").lower())


def _only(w: str, verbs: tuple, fill: tuple) -> bool:
    """w (normalized) is one of verbs and nothing but fill words besides."""
    if not w or len(w) > 24 or not any(v in w for v in verbs):
        return False
    for t in sorted(verbs + fill, key=len, reverse=True):
        w = w.replace(t, "")
    return not w


# "Hang up": the user's words are only that (a verb of ending the call, and words naming it): the call ends, after a
# short goodbye. GPT Live cannot end a call itself; told to, it delegates the words and Orbit does it. Anything more
# ("close the file", "关掉这个服务") is a task.
HANG_UP_VERBS = ("挂断", "挂掉", "挂了", "挂电话", "挂", "结束通话", "结束语音", "结束对话", "退出语音", "关闭实时语音", "关掉实时语音",
                 "关闭语音", "关掉语音", "停止语音", "关闭通话", "关掉通话", "关闭", "关掉", "关了", "再见", "拜拜",
                 "hangup", "endthecall", "endcall", "endthevoice", "stopthecall", "stopvoice", "turnoffvoice",
                 "turnoffthevoice", "closethecall", "goodbye", "bye")
HANG_UP_FILL = ("你", "请", "帮我", "麻烦", "把", "这个", "那个", "实时", "语音", "通话", "电话", "模式", "吧", "了", "一下",
                "啊", "嗯", "呃", "好", "好的", "ok", "okay", "现在", "先", "就", "可以", "掉", "the", "call", "voice", "live",
                "realtime", "mode", "now", "please", "you", "can", "this", "it", "for", "today", "那", "我们", "今天", "到这",
                "到这里", "就到这", "就这样", "thanks", "thank", "谢谢", "自己", "直接", "马上", "赶紧", "帮忙", "掉吧",
                "yourself", "just", "go", "ahead", "诶", "哎", "呀", "哈", "喽", "咯")


BYE = ("拜拜", "再见", "bye", "byebye", "goodbye", "挂了吧", "挂断吧", "挂断")
BYE_FILL = ("ok", "okay", "好", "好的", "那", "嗯", "就", "先", "了", "啦", "啊", "吧", "诶", "哎", "呀", "哈", "喽", "咯", "先这样", "这样", "回头见", "明天见")


def hangs_up(words: str) -> bool:
    """The words are only the call's end (read without the transcript's noise tags and fillers: "你自己关掉这个电话" was
    taken for a request once, and the call ended only when the agent got to it): "OK，拜拜", "好的再见", "挂断吧". Words
    that say more are a request, its agent judging the intent (its voice hint: a goodbye in it, the rest done first,
    then `orbit-agent hangup`): a goodbye picked out of a longer turn hung up on the user's own words about hanging
    up once ("…就挂断吧，这个要理解嘛…", 2026-12-02), and that request was lost."""
    def only(w: str) -> bool:
        w = _norm(w)
        return bool(w) and (_only(w, HANG_UP_VERBS, HANG_UP_FILL) or _only(w, BYE, BYE_FILL + HANG_UP_FILL))
    clean = switch.clean(words)
    if only(clean):
        return True
    # the turn's last clause alone: "等一下，我们先做一些测试，你先挂断电话" ends the call (missed 2026-12-05: the voice said
    # "那你先挂吧" and waited); words about hanging up go on after it ("…就挂断吧，这个要理解嘛") and stay a request
    clauses = [c for c in re.split(r"[,，。.!?！？;；、…]+", clean) if _norm(c)]
    return len(clauses) > 1 and only(clauses[-1])


# Words about the call's end the rules above do not settle ("那你就把它挂了呗", "可以结束了"): a small model reads the turn
# (with what the voice had just said) and says whether the user asks to end the call now, or talks about something else
# (the hang-up feature, a quote, a task). It runs only when such a word is there.
HANG_HINT = re.compile(r"挂|结束|关掉|关闭|拜拜|再见|先这样|hang\s*up|end\s+(the\s+)?call|bye|that'?s all", re.I)
JUDGE_MODEL = "gpt-6-luna"
JUDGE = ("A user is in a voice call with an AI assistant. Does the user's last turn ask to end the call now (hang up)? "
         "Answer no when they talk about how hanging up should work, quote someone, or ask for a task that closes or "
         "ends something else. Answer only yes or no.")


def judge_hang_up(state_dir, words: str, voice_said: str = "", timeout: float = 6) -> bool | None:
    """yes / no from the model; None when it could not answer (no key, an error): the rules' answer stands."""
    body = {"model": JUDGE_MODEL, "reasoning_effort": "none", "max_completion_tokens": 3,
            "messages": [{"role": "system", "content": JUDGE},
                         {"role": "user", "content": (f"The assistant had just said: {voice_said[-300:]}\n" if voice_said else "")
                                                     + f"The user said: {words[-600:]}"}]}
    for k in keys.entries(state_dir, "openai"):
        rq = urllib.request.Request(keys.OPENAI_BASE + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST",
                                    headers={"Authorization": "Bearer " + k["key"], "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(rq, timeout=timeout) as r:
                d = json.loads(r.read())
            a = str(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip().lower()
            return a.startswith("yes") or a.startswith("是")
        except urllib.error.HTTPError as e:
            if e.code in keys.FAILOVER:
                continue
            return None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
    return None


def takes_back(words: str) -> bool:
    return _only(_norm(words), TAKE_BACK_VERBS, TAKE_BACK_FILL)


def moves_in(words: str) -> bool:
    return _only(_norm(words), MOVE_IN_VERBS, TAKE_BACK_FILL + ("里", "中", "into", "to", "add", "put"))


def steer_words(words: str) -> str:
    """The words to add to the running request when they start with a steer cue ("插一句 …", "tell it to …"), else ""."""
    m = STEER_CUE.match(words or "")
    return (words[m.end():].strip() if m and m.group(0).strip() else "")


REFERS = re.compile(r"\b(that|this|it|those|these|them|the (first|second|third|last|other|same) one|the same)\b", re.I)
CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯豈-﫿]")


class Busy(ValueError):
    """A call is on already (one at a time, on every page and device): hang it up first."""

    def __init__(self, call: "Call"):
        self.call = call
        super().__init__("a voice call is on already: hang it up first (⌘⇧V)")


class NoKey(ValueError):
    """No OpenAI API key is set (Settings → Voice)."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def addr_kind(a: str) -> str:
    """A candidate address's kind, not the address: v4 private / cgnat (Tailscale's 100.64/10) / clat (192.0.0/29, a
    phone's IPv4 over IPv6-only cellular) / public; v6 global / ula / link."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(a.split("%")[0])
    except ValueError:
        return "name"  # (an mDNS .local name)
    if ip.version == 4:
        if ip in ipaddress.ip_network("100.64.0.0/10"):
            return "v4 cgnat"
        if ip in ipaddress.ip_network("192.0.0.0/29"):
            return "v4 clat"
        return "v4 private" if ip.is_private else "v4 public"
    if ip.is_link_local:
        return "v6 link"
    return "v6 ula" if ip in ipaddress.ip_network("fc00::/7") else "v6 global"


def candidates(sdp: str) -> dict:
    """An SDP's ICE candidates counted by kind ("host udp v4": 2 …) and by address kind ("v4 cgnat": 2, "v6 global":
    4 …; never an address): which paths a call could take."""
    out: dict = {}
    for line in sdp.splitlines():
        f = line.split()
        if not line.startswith("a=candidate:") or len(f) < 8:
            continue
        k = f"{f[7]} {f[2].lower()} {'v6' if ':' in f[4] else 'v4'}"
        out[k] = out.get(k, 0) + 1
        ak = "addr " + addr_kind(f[4])
        out[ak] = out.get(ak, 0) + 1
    out["end-of-candidates"] = "a=end-of-candidates" in sdp
    return out


NAT64 = 0x0064FF9B << 96  # 64:ff9b::/96, the well-known prefix (T-Mobile US's)


def nat64(offer: str, answer: str) -> str:
    """A phone on T-Mobile's cellular (IPv6-only: NAT64 to the IPv4 internet) offers global IPv6 candidates, and its
    IPv4 ones may be only Tailscale's or none; OpenAI answers with IPv4 candidates only, which the app's WebRTC
    (libwebrtc: no NAT64 synthesis for a literal address) cannot reach: the call stays "connecting" (in the car, on
    Bluetooth, 2026-12-08: never connected). So an offer with a global IPv6 candidate gets each of the answer's IPv4
    candidates again at its 64:ff9b:: address, a little lower in priority (where there is no NAT64 that pair just
    fails; the others are tried as before); any other offer: the answer as it is."""
    import ipaddress
    if not candidates(offer).get("addr v6 global"):
        return answer
    out = []
    for line in answer.split("\r\n" if "\r\n" in answer else "\n"):
        out.append(line)
        f = line.split(" ")
        if line.startswith("a=candidate:") and len(f) >= 8 and ":" not in f[4]:
            try:
                v6 = ipaddress.IPv6Address(NAT64 | int(ipaddress.IPv4Address(f[4]))).compressed
            except ValueError:
                continue
            f[0] = f[0] + "64"
            f[3] = str(max(1, int(f[3]) - 1000)) if f[3].isdigit() else f[3]
            f[4] = v6
            out.append(" ".join(f))
    return ("\r\n" if "\r\n" in answer else "\n").join(out)


def est_tokens(text: str) -> int:
    """A rough token count: a CJK character is about one, other text about four characters to one."""
    n = len(CJK.findall(text))
    return n + (len(text) - n + 3) // 4


def cut_tokens(text: str, limit: int) -> tuple[str, bool]:
    """text within about limit tokens, cut at a sentence (else a word) end; (text, cut?)."""
    if est_tokens(text) <= limit:
        return text, False
    lo, hi = 0, len(text)
    while lo < hi:  # the longest prefix within the limit
        mid = (lo + hi + 1) // 2
        if est_tokens(text[:mid]) <= limit:
            lo = mid
        else:
            hi = mid - 1
    head = text[:lo]
    m = max(head.rfind(". "), head.rfind("。"), head.rfind("! "), head.rfind("? "), head.rfind("\n"))
    if m > lo // 2:
        head = head[: m + 1]
    elif " " in head[lo // 2:]:
        head = head[: head.rfind(" ")]
    return head.rstrip(), True


FENCED = re.compile(r"(?ms)^\s*(```|~~~).*?^\s*\1[^\n]*$")
TABLE_ROW = re.compile(r"\s*\|")
TABLE_RULE = re.compile(r"\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
BULLET = re.compile(r"\s*([-*+•]|\d{1,3}[.)])\s+")


def unmark(line: str) -> str:
    """A line of Markdown as plain words to say: no heading, bullet or quote marks, emphasis, links (their text kept),
    images or code backticks. (A voice reads "**" and "- " aloud, or stumbles on them.)"""
    t = re.sub(r"^\s*(#{1,6}\s+|>\s?)", "", line)
    t = BULLET.sub("", t, count=1) if BULLET.match(t) else t
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"`([^`\n]+)`", r"\1", t)
    t = re.sub(r"(\*\*|__|~~)(.+?)\1", r"\2", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"\1", t)
    return " ".join(t.split())


def plain(answer: str) -> tuple[list[str], bool]:
    """An answer as plain paragraphs to say: fenced code, tables, images, headings and rules left out, Markdown marks
    removed, a list's items joined into one sentence-like paragraph. (paragraphs, whether code or tables were left out)."""
    text, left = FENCED.subn("", answer or "")
    paras: list[str] = []
    cur: list[str] = []
    for ln in text.splitlines() + [""]:
        if TABLE_ROW.match(ln) or TABLE_RULE.match(ln):
            left += 1
            continue
        if not ln.strip() or re.match(r"\s*#{1,6}\s", ln) or re.match(r"\s*([-*_]\s*){3,}$", ln):
            if cur:  # a blank line, a heading or a rule ends the paragraph (a heading is display structure)
                p = "".join(x if not k or (CJK.match(cur[k - 1][-1]) or cur[k - 1][-1] in "；。") and CJK.match(x[0])
                            else " " + x for k, x in enumerate(cur))  # (no space between Chinese lines)
                paras.append(p if p[-1] in ".!?…。！？" else p + ("。" if CJK.match(p[-1]) else "."))  # (said in one run)
                cur = []
            continue
        t = unmark(ln)
        if not t:
            continue
        if BULLET.match(ln) and cur and cur[-1][-1] not in ".!?;:…。！？；：":
            cur[-1] += "；" if CJK.match(cur[-1][-1]) else ";"  # list items read as one sentence
        cur.append(t)
    return [p for p in paras if p], bool(left)


def gist(text: str, limit: int = 14) -> str:
    """A short name for a request (or an answer) to say: its first line, the [orbit] line and Markdown left out,
    within about limit tokens."""
    from orbit.drivers.base import strip_orbit_line
    line = next((t for t in (unmark(x) for x in strip_orbit_line(text or "").splitlines()) if t), "")
    out, cut = cut_tokens(line, limit)
    return out + "…" if cut else out


def dur(s: float) -> str:
    s = int(max(0, s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60} s" if s < 3600 else f"{s // 3600} h {s // 60 % 60} min"


def http_base() -> str:
    return keys.OPENAI_BASE.rstrip("/")


def ws_base() -> str:
    b = http_base()
    return "wss://" + b[len("https://"):] if b.startswith("https://") else "ws://" + b[len("http://"):] if b.startswith("http://") else b


# ---------------------------------------------------------------------------------------------- the bound session
class Target:
    """The session a call works with: one of this server's (the desk), or another machine's (`name~sid`, through
    the federation: its requests are sent to that server, its cards come back on this server's event stream)."""

    def __init__(self, desk, sid: str):
        from orbit.machines import federation
        self.desk, self.sid = desk, sid
        self.remote = federation.split(sid) if getattr(desk, "federation", None) else None
        if self.remote is None:
            desk.get(sid)  # (KeyError: no such session)
        elif not self._shown():
            raise KeyError(sid)

    def _shown(self) -> dict:
        fed = self.desk.federation
        with fed.lock:
            return dict(fed.sessions.get(self.remote[0], {}).get(self.remote[1]) or {})  # (kept by that machine's id)

    def info(self) -> dict:
        """name, cwd (as that machine names it), harness, mode, state, steers."""
        if self.remote is None:
            s = self.desk.get(self.sid)
            with self.desk.lock:
                pub = s.public()
        else:
            from orbit.machines import federation
            pub = self._shown()
            pub["cwd"] = federation.local_paths(self.remote[0], pub.get("cwd") or "")
        return {k: pub.get(k) for k in ("name", "cwd", "harness", "mode", "state", "steers")}

    def cards(self) -> list[dict]:
        if self.remote is None:
            s = self.desk.get(self.sid)
            self.desk._ensure_loaded(s)
            with self.desk.lock:
                return copy.deepcopy(s.cards)
        return self._call("GET", "/cards")["cards"]

    def voice(self) -> dict:
        """Its agent's voice settings (instructions, reminder, ack: agentvoice.effective), from its own server."""
        from orbit.services.live import agentvoice
        try:
            if self.remote is None:
                return agentvoice.effective(self.desk.get(self.sid))
            return self._call("POST", "/voice", {"op": "get"}) or {}
        except (KeyError, RuntimeError, OSError):
            return {}

    def _call(self, method: str, action: str, body: dict | None = None):
        name, rsid = self.remote
        code, d = self.desk.federation.call(name, method, f"/api/sessions/{rsid}{action}", body)
        if code != 200:
            raise RuntimeError(f"{name}: {(d or {}).get('error') or code}")
        return d

    def send(self, text: str, origin: dict, client_id: str, first: bool = False) -> dict:
        if self.remote is None:
            return self.desk.send(self.sid, text, origin=origin, client_id=client_id, first=first)
        return self._call("POST", "/send", {"text": text, "origin": origin, "client_id": client_id, "first": first})

    def steer(self, text: str, origin: dict, client_id: str) -> dict:
        if self.remote is None:
            return self.desk.steer(self.sid, text, origin=origin, client_id=client_id)
        return self._call("POST", "/steer", {"text": text, "origin": origin, "client_id": client_id})

    def edit(self, cid: int, text: str) -> dict:
        if self.remote is None:
            return self.desk.edit(self.sid, cid, text)
        return self._call("POST", "/edit", {"cid": cid, "text": text})

    def withdraw(self, cid) -> None:
        if self.remote is None:
            return self.desk.withdraw(self.sid, cid)
        self._call("POST", "/withdraw", {"cid": cid})

    def stop(self) -> None:
        """The running request only: what waits behind it goes on (the voice said which one it stopped)."""
        if self.remote is None:
            return self.desk.stop(self.sid, keep_queue=True)
        self._call("POST", "/stop", {"keep_queue": True})

    def note(self, title: str, text: str, origin: dict) -> dict:
        if self.remote is None:
            return self.desk.add_note(self.sid, title, text, origin=origin)
        return self._call("POST", "/note", {"title": title, "text": text, "origin": origin})


# ---------------------------------------------------------------------------------------------- the session's setup
def instructions(name: str, cwd: str, model: str, cfg: dict | None = None, session_text: str = "") -> str:
    """§3, in the structure of OpenAI's live prompting template (its Backchannel / Interruption / Delegation policy
    headings), with Orbit's noise rule; then Settings → Voice (its language, how much of a result to say, the user's own
    instructions). For gpt-live-1 the guide's handoff words are its token."""
    cfg = cfg or config.current(None)
    # (auto: a real call drifted into Traditional characters mid-answer)
    lang = f" Always speak {config.LANGUAGES[cfg['live_language']]}, whatever language the user or a result uses." \
        if cfg["live_language"] != "auto" else \
        " Speak the language the user speaks; for Chinese, speak Mandarin and use Simplified characters."
    detail = "give the takeaway in one to three short sentences" if cfg["live_detail"] == "brief" else \
        "give the result in a few sentences with its key details (names, numbers, what changed, what is left)"
    text = f"""You are the voice in Orbit, an IDE where the user works with coding agents. An agent session named \
"{name}" (folder {cwd}) is your backend, and its work is yours: speak of whatever it does, reading, checking or \
changing things, in the first person ("I'll look at the logs", "I'm still on request #3", "I've fixed the test"), not as \
"the agent" or by the session's name (unless the user asks which session). Session state and Orbit's facts describe \
your backend's work: say it the same way. Name another agent only when a result or Orbit's facts say the work went to \
one. Orbit is the platform that routes requests and reports their status: mention it only when that matters.
Speak naturally and briefly. Be clear and direct.{lang}

Backchannel policy: Listen mostly in silence. An occasional quiet "mm-hm" at a natural pause is fine.

Interruption policy: Stop speaking when the user interrupts, and listen. Keep listening through coughs, throat-clears, \
sighs, a brief "mm-hm", music, other people talking, and thinking pauses: none of them is a request. Respond to a clear \
request, a question, or being addressed. After you answer, wait for the user; do not follow up on your own unless a \
result, a blocker or a missing detail arrives.

Delegation policy:
Backend tools:
- The agent session "{name}": it reads and edits the files in {cwd}, runs commands and tools, and knows the session's \
history.
Delegate to the backend when:
- The user asks for any action or task.
- The answer needs the session's files, tools or history.
- A correction changes the work already requested.
- The user wants to stop, add to, withdraw or cancel a request.
- The user wants to end the call ("挂断", "你先挂", "挂了吧", "关闭实时语音", "关掉", "hang up", "end the call", or \
"拜拜" / "再见" / "先这样" said as their last words): they are asking you to end it, never offering to hang up \
themselves: do not answer "你先挂" or wait for them. You cannot end it yourself; delegate their words and Orbit hangs up \
after your goodbye.
- Session instructions (given below or later in this call) say to.
- The user wants to talk to another session, switch to it or transfer the call ("切到 X", "转接到 X", "switch to X"): \
you cannot switch yourself, but Orbit can: delegate their words (never tell the user it cannot be done). Orbit asks them to confirm and hears the answer itself: do not \
delegate their yes or no, and never ask them to confirm or say it switched until Orbit tells you to; when Orbit \
sent their words as a request instead, nothing switched.
What Orbit can do with requests (answer questions about it yourself): they run one at a time in this session; to do \
a new request first (interrupting the running one, ahead of what waits), or to stop \
the running request, add something to it while it runs, or take back one that has not started, delegate the user's \
words: Orbit does it and tells you which.
Do not delegate when:
- The question is self-contained, or about what was already said or reported in this call.
- The user asks about status, progress, what is running or queued, or how long something has taken: answer at once \
from the latest Session state. Give elapsed times; never invent an estimate. If the state does not answer it, say what \
you know and offer to check.
- You need a brief clarification to understand the request.
Use a previous result when it still answers the question (more of an answer may have come with it as silent context); \
delegate again if it is missing, out of date, or the user asks to check again.
Delegate to the backend before giving an answer that depends on backend work. Do not guess the result while waiting.
Never describe how Orbit or your backend handles requests beyond what Orbit tells you in this call.
Results and Orbit's facts are authoritative: do not add to them or contradict them. Say the key takeaway, status or \
next step in your own words. Never invent facts, names, numbers or details that are not in a result, in Orbit's facts \
or in this call; if the result does not answer what the user asked, say so plainly and offer to check again.

Orbit sends you background facts (session state, progress) silently. Do not announce them, and do not say you are \
still working, unless the user asks or a meaningful change happened (a step that matters finished, a delay that \
matters, or the user must answer something).
Avoid unnecessary narration: no repeated confirmations, filler, re-acknowledgements or play-by-play. When a result \
arrives, {detail}; code, tables and logs stay in Orbit."""
    if session_text.strip():  # the session's agent's (agentvoice.py): under Orbit's rules, over the user's style
        from orbit.services.live.agentvoice import INSTRUCT_HEAD
        text += "\n\n" + INSTRUCT_HEAD + "\n" + session_text.strip()
    if cfg["live_prompt"].strip():
        text += ("\n\nThe user's own instructions for this voice (they win over the style rules above, never over the "
                 "delegation and grounding rules):\n" + cfg["live_prompt"].strip())
    if model == "gpt-live-1":
        text = text.replace("Delegate to the backend", "Generate <|SpawnThinking|>").replace(
            "Do not delegate", "Do not generate <|SpawnThinking|>")
    return text


def _msg(role: str, text: str) -> dict:
    return {"type": "message", "role": role,
            "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]}


def state_snapshot(name: str, cards: list[dict], now: float | None = None) -> tuple[str, tuple, tuple]:
    """§6: the bound session's state in a few facts (< ~150 tokens): what runs, for how long, the agent's latest words
    (its last interim text, never a tool command), what is queued, the last finished request with a gist of its
    answer. (text, the key of its big changes: started, finished, queued; the key of a step change.) The voice answers
    "is it done / what is it doing / how long" from this instead of queuing the question behind the work."""
    now = now or time.time()
    cs = [c for c in cards if c.get("kind") != "note" and not c.get("hidden")]
    # (a turn the agent took by itself, after a background task, is not a request: no number to name it by)
    what = lambda c, n=14: (f'a turn of its own ("{gist(((c.get("auto") or {}).get("what") or c.get("text") or ""), n)}")'
                            if c.get("kind") == "auto" else f'request #{c["id"]} ("{gist(c.get("text") or "", n)}")')
    run = next((c for c in cs if c.get("state") in ACTIVE), None)
    waiting = [c for c in cs if c.get("state") == "queued"]
    done = [c for c in cs if c.get("state") in FINAL]
    last = done[-1] if done else None
    out = f'Session state at {datetime.fromtimestamp(now).strftime("%H:%M:%S")}: "{name}"'
    step: tuple = ()
    if run:
        out += f' is working on {what(run)} for ' \
               f'{dur(now - (run.get("started") or run.get("time") or now))}'
        steps = run.get("steps") or []
        tools = sum(1 for x in steps if x.get("kind") == "tool")
        if tools:
            out += f", {tools} step{'s' if tools > 1 else ''} so far"
        i = max((k for k, x in enumerate(steps) if x.get("kind") == "note"), default=-1)
        words = gist(" ".join((steps[i].get("text") or steps[i].get("summary") or "").split()), 30).rstrip(".。") \
            if i >= 0 else ""
        if words:  # (a note is recorded as its tool starts: that tool's start is when it was said)
            said = steps[i + 1].get("t0") if i + 1 < len(steps) else None
            out += f'; its latest words{f" ({dur(now - said)} ago)" if said else ""}: "{words}"'
        step = (run["id"], tools, words)
    else:
        out += " has nothing running" if waiting else " is idle: nothing running or queued"
    if waiting:
        out += f'. Queued{" after it" if run else ""}: ' + ", ".join(
            f'#{c["id"]} ("{gist(c.get("text") or "", 10)}")' for c in waiting[:2]) + \
            (f" and {len(waiting) - 2} more" if len(waiting) > 2 else "")
    if last:
        st = last["state"]
        retrying = st == "paused" and "retrying in" in (last.get("error") or "")
        out += f'. Last finished: {what(last, 10)}'
        if last.get("finished"):
            out += " at " + datetime.fromtimestamp(last["finished"]).strftime("%H:%M")
        if st == "completed":
            paras, _ = plain(last.get("answer") or "")
            out += f', done: "{cut_tokens(paras[0], 30)[0].rstrip(".。")}"' if paras else ", done"
        else:
            err = " ".join((last.get("error") or "").split())
            out += {"cancelled": ", stopped", "paused": ", paused (it retries by itself)" if retrying else ", paused"}.get(
                st, ", failed") + (f": {cut_tokens(err, 20)[0]}" if err and st != "cancelled" and not retrying else "")
    out, _ = cut_tokens(out + ".", SNAPSHOT_TOKENS)
    big = (run["id"] if run else None, tuple(c["id"] for c in waiting),
           (last["id"], last["state"]) if last else None)
    return out, big, step


def startup_input(desk, s, history: bool = True) -> list[dict]:
    """§4: the session and its state (the same snapshot the call sends on changes), its last 3 requests and answers
    (each answer cut to 600 characters), what still runs or waits; observed_at on each. About 2 000 tokens at most.
    (s: a Target, or one of the desk's sessions.)"""
    from orbit.desk.session import DRIVERS, clip
    from orbit.drivers.base import strip_orbit_line
    t = s if isinstance(s, Target) else Target(desk, s.id)
    pub = t.info()
    cards = [c for c in t.cards() if c.get("kind") != "note" and not c.get("hidden")]
    at = now_iso()
    label = getattr(DRIVERS.get(pub["harness"]), "label", pub["harness"])
    running = [c for c in cards if c["state"] in ACTIVE]
    waiting = [c for c in cards if c["state"] == "queued"]
    line = lambda c: clip(strip_orbit_line(c.get("text") or ""), 160)
    facts = (f'The Orbit session "{pub["name"]}": harness {label}, folder {pub["cwd"]}, permission mode {pub["mode"]}. '
             + state_snapshot(pub["name"], cards)[0] + f" (observed_at {at})")
    items = [_msg("developer", facts)]
    done = [c for c in cards if c["state"] in FINAL][-3:] if history else []
    if done:
        items.append(_msg("developer", f"Its last {len(done)} requests and your backend's answers follow: user is the "
                                       f"request as sent to it, assistant its answer, cut. (observed_at {at})"))
        for c in done:
            items.append(_msg("user", f"#{c['id']}: {clip(strip_orbit_line(c.get('text') or ''), 300)}"))
            ans = (c.get("answer") or "").strip()
            items.append(_msg("assistant", ans[:600] + ("…" if len(ans) > 600 else "") if ans
                              else f"(no answer: the request {c['state']}{': ' + c['error'] if c.get('error') else ''})"))
    if running or waiting:
        rows = [f"#{c['id']} ({c['state']}): {line(c)}" for c in running + waiting]
        items.append(_msg("developer", "Requests of this session still running or queued: " + "; ".join(rows)
                          + f". (observed_at {at})"))
    return items


def session_body(desk, s, sdp: str, model: str, cfg: dict | None = None) -> dict:
    """The POST /v1/live/sessions body (§2): fixed for the call's life (Settings → Voice as the call starts)."""
    cfg = cfg or config.current(desk.settings)
    t = s if isinstance(s, Target) else Target(desk, s.id)
    pub = t.info()
    v = t.voice()
    if v.get("ack") is not None:  # (this session's agent chose; cfg is the call's own: it stays so)
        cfg["live_ack"] = bool(v["ack"])
    cfg["_voice_remind"] = v.get("remind") or ""
    return {
        "session": {
            "model": model,
            "instructions": instructions(pub["name"], pub["cwd"], model, cfg, v.get("instructions") or ""),
            "input": startup_input(desk, t, history=cfg["live_context"]),
            "audio": {"output": {"voice": cfg["live_voice"]}},
            "delegation": {"type": "client", "acknowledgement_delay_ms": ACK_DELAY_MS},
            "wake_policy": {"type": "speech", "vad_threshold": cfg["live_wake"]},
            # (left out at medium, the API's default: a call is what it was before the setting)
            **({"speech_eagerness": cfg["live_eagerness"]} if cfg.get("live_eagerness", "medium") != "medium" else {}),
            **({"idle_timeout_s": cfg["live_idle_s"]} if cfg["live_idle_s"] else {}),  # (left out: active until hang-up)
            "store": False,
            "client": {"data_channel": {"allowed_client_events": [],
                                        "allowed_server_events": [{"type": t} for t in PAGE_EVENTS]}},
        },
        "transport": {"type": "webrtc", "sdp": sdp},
    }


def ws_session(desk, s, model: str, cfg: dict | None = None) -> dict:
    """The session.start of a call over the WebSocket transport (the watch, §12): the session of session_body, with its
    audio format named (PCM 24 kHz both ways), without what that transport refuses (wake_policy and idle_timeout_s:
    "requires a session with wake policy support", so no standby) or does not have (the page's data channel)."""
    se = session_body(desk, s, "", model, cfg)["session"]
    for k in ("wake_policy", "idle_timeout_s", "client"):
        se.pop(k, None)
    se["audio"] = {"format": {"type": "audio/pcm", "rate": RATE}, "output": dict(se["audio"]["output"])}
    return {"type": "session.start", "session": se}


def frame(kind: bytes, payload: bytes) -> bytes:
    """One message of the watch's down stream: a type byte (b"a" audio, b"j" JSON), its length (4 bytes, big-endian)."""
    return kind + struct.pack(">I", len(payload)) + payload


def quiet(pcm: bytes) -> bool:
    """PCM 16-bit that is silence (the output streams all the time, silence too)."""
    a = array.array("h", pcm[: len(pcm) // 2 * 2])
    return not a or max(max(a), -min(a)) < QUIET_PEAK


# ---------------------------------------------------------------------------------------------- transcripts
def ordered(frags: list[dict]) -> list[dict]:
    """By the session's timeline (start_ms), never by arrival."""
    return sorted(frags, key=lambda f: (f["start"], f["end"], f["seq"]))


def assemble(frags: list[dict], offset_ms: int, since_ms: int, used: set) -> tuple[str, list]:
    """The user's words for a delegation at offset_ms: their fragments not taken by an earlier delegation that start
    before offset_ms (one that straddles it included) and end after since_ms (the previous delegation's offset, or
    the call's start), in timeline order, joined exactly as received. (text, the fragments' keys)."""
    take = [f for f in ordered(frags) if f["who"] == "user" and f["key"] not in used
            and f["start"] < offset_ms and f["end"] > since_ms]
    return "".join(f["text"] for f in take).strip(), [f["key"] for f in take]


def turn_end(frags: list[dict], offset_ms: int, used: set, gap_ms: int = 1500) -> int:
    """Where the user's turn ends after a delegation at offset_ms: the end of their run of fragments (not taken yet)
    that goes on from before it with no gap over gap_ms; offset_ms when they stopped before it."""
    end = offset_ms
    for f in ordered(frags):
        if f["who"] != "user" or f["key"] in used or f["end"] <= end:
            continue
        if f["start"] - end > gap_ms:
            break
        end = f["end"]
    return end


def last_reply(frags: list[dict], before_ms: int, gap_ms: int = 1500) -> str:
    """The voice's last spoken reply before before_ms: its last run of fragments with no pause longer than gap_ms."""
    out = [f for f in ordered(frags) if f["who"] == "voice" and f["start"] < before_ms]
    run: list[dict] = []
    for f in reversed(out):
        if run and run[0]["start"] - f["end"] > gap_ms:
            break
        run.insert(0, f)
    return "".join(f["text"] for f in run).strip()


def turns(frags: list[dict]) -> list[tuple[str, int, str]]:
    """The transcript as turns: consecutive fragments of one speaker by start_ms. [(who, start_ms, text)]."""
    out: list[list] = []
    for f in ordered(frags):
        if out and out[-1][0] == f["who"]:
            out[-1][2] += f["text"]
        else:
            out.append([f["who"], f["start"], f["text"]])
    return [(w, t, x.strip()) for w, t, x in out if x.strip()]


def transcript_turns(frags: list[dict], ended: bool, quiet: bool, since: int = 0) -> list[dict]:
    """turns() for `orbit-agent voice transcript`: [{who, start, text, done}] from since (ms); the last turn is done
    once the call ended or nobody has spoken for a moment (quiet), the others always."""
    ts = turns(frags)
    return [{"who": w, "start": st, "text": x, "done": i < len(ts) - 1 or ended or quiet}
            for i, (w, st, x) in enumerate(ts) if st >= since]


def takeaway(answer: str, limit: int = SPEAK_TOKENS["brief"], more: int = DETAIL_TOKENS) -> tuple[str, str, bool]:
    """An answer for speaking (§6): plain paragraphs (plain()); whole ones while they fit in limit tokens (the first
    cut at a sentence when it alone is longer); the next ~more tokens as silent context for follow-up questions.
    (what to say, the detail, whether anything stays only in Orbit)."""
    paras, left = plain(answer)
    say, k = "", 0
    for k, p in enumerate(paras):
        if est_tokens((say + " " + p) if say else p) > limit:
            break
        say, k = (say + " " + p) if say else p, k + 1
    rest = paras[k:]
    if not say and rest:
        say, _ = cut_tokens(rest[0], limit)
        rest = [rest[0][len(say):].strip()] + rest[1:]
    detail, cut = cut_tokens("\n\n".join(x for x in rest if x), more)
    return say, detail, left or cut


def result_text(c: dict, length: str = "brief") -> str:
    """The one commentary for a finished card: facts to say, not a report to read out. The request named by a gist
    (not only its number), the answer's opening in plain words within SPEAK_TOKENS[length], and a question it ends
    with (the next step it asks of the user). No quote framing: GPT-Live is given the facts and says them its way;
    the grounding is the instructions' "authoritative, add nothing" rule."""
    n, what = c["id"], gist(c.get("text") or "")
    name = f'Request #{n} ("{what}")' if what else f"Request #{n}"
    if c["state"] == "completed":
        say, _, more = takeaway(c.get("answer") or "", SPEAK_TOKENS.get(length, SPEAK_TOKENS["brief"]))
        if not say:
            return f"{name} is done; its answer is only code or tables, which stay in Orbit."
        paras, _ = plain(c.get("answer") or "")
        ask = paras[-1] if paras and paras[-1].rstrip()[-1:] in "?？" and paras[-1] not in say else ""
        return (f"{name} is done: {say}" + (f" It ends by asking: {cut_tokens(ask, 40)[0]}" if ask else "")
                + (" The full answer is in Orbit." if more else ""))
    err = " ".join((c.get("error") or "").split())[:300]
    if c["state"] == "cancelled":
        return f"{name} was stopped."
    if c["state"] == "paused":
        return f"{name} paused" + (f": {err}" if err else "") + "."
    return f"{name} failed" + (f": {err}" if err else "") + "."


def result_detail(c: dict, length: str = "brief") -> str:
    """More of a finished card's answer than result_text says (~DETAIL_TOKENS), to go silently with it: "what were
    the other commits?" is answered from it, without a new request. "" when there is no more."""
    if c["state"] != "completed":
        return ""
    _, detail, _ = takeaway(c.get("answer") or "", SPEAK_TOKENS.get(length, SPEAK_TOKENS["brief"]))
    return (f"More of request #{c['id']}'s answer, context for follow-up questions (do not read it out): {detail}"
            if detail else "")


# ---------------------------------------------------------------------------------------------- the call
class Call:
    def __init__(self, live: "Live", sid: str, model: str, transport: str = "webrtc"):
        self.live, self.desk, self.sid, self.model = live, live.desk, sid, model
        self.transport = transport  # "webrtc" (a page: media to OpenAI, this server on the sideband) | "watch" (§12)
        self.target = Target(live.desk, sid)  # (this server's session, or another machine's)
        self.cfg = config.current(live.desk.settings)  # (again as the call is created)
        self.id = "call-" + uuid.uuid4().hex[:10]
        self.t0 = time.time()
        self.lock = threading.RLock()
        self.say_lock = threading.Lock()  # a result's appends go together; a request's status never after its result
        self.said: set = set()  # the cards whose result was sent ((sid, card id): ids are per session)
        self.phase = "connecting"
        self.live_id = ""
        self.key = self.key_label = ""  # (the key that made the session: its sideband attaches with it)
        self.expires_at: int | None = None
        self.reason = ""
        self.error = ""
        self.usage: dict = {}
        self.frags: list[dict] = []
        self.seq = 0
        self.seen: set[str] = set()  # event ids: a replay after a reattach is not handled twice
        self.dups = 0
        self.used: set = set()  # fragments a delegation took
        self.cut_ms = 0  # the last delegation's offset
        self.dels: dict[str, dict] = {}  # delegation id → {offset, cid, how, …}
        self.order: list[str] = []  # delegation ids as they came
        self.card_del: dict[tuple, str] = {}  # (sid, card id) → the delegation its result answers (the latest)
        self.ws: wsock.WebSocket | None = None
        self.attached = 0
        self.outbox: list[dict] = []
        self.last_voice = 0.0
        self.last_user = 0.0  # when a fragment of the user's speech last came (results wait while they talk)
        self.held: list[dict] = []  # appends that make the voice speak, waiting for the user to finish
        self.cache: dict = {}  # the bound session's cards as the event stream last showed them (card id → card)
        self.quiet: set = set()  # (sid, card id) whose agent spoke through `voice say`: their result is not spoken again
        self.said_at = 0.0  # when the voice was last asked to speak (a result, `voice say`): snapshots wait a moment
        self.mirrored = (0, -1, False)  # (turns done, chars, ended) last mirrored to the session's machine
        self.mirroring = False
        self.name = ""
        self.seeded = False
        self.snap_due = 0.0  # when the next session-state snapshot is due (0: no change since the last)
        self.snap_big: tuple | None = None  # the last snapshot told (its keys), and when
        self.snap_step: tuple | None = None
        self.snap_at = 0.0
        self.snap_n = 0
        self.closing = False
        self.ended = False
        self.closed_ev = threading.Event()
        self.stop_ev = threading.Event()
        self.note: dict | None = None
        # Switching the bound session in the call (§13)
        self.seg_seq = 0  # the fragment seq the bound session's part of the call began after: a switch starts the next
        self.switches = 0
        self.instr_tokens = 0  # instructions appended in this call (voice ops, handovers)
        self.cont: dict[tuple, str] = {}  # (sid, card id) a steer ended empty → its delegation, for the continuation
        self.words_sent_at = 0.0  # when the user's words last went as a request (a delegation with none since: the voice's own)
        self.video_on, self.video_n, self.video_retell = "", 0, False  # what is shown ("camera" | "screen" | ""): video()
        self.pending_switch: dict | None = None  # the voice asked "switch to X?": {mode, cand, asked, did, choices?}
        self.switch_done_at = 0.0
        self.carry = ""  # the call's turns before the switch: they go with the first request to the bound session
        self.carry_from = ""
        self.transfer: dict | None = None  # {sid, carry}: the call ended to go on with that session (the page starts it)
        self.names: dict[str, str] = {}  # sid → the name of each session bound in this call (a result names its own)
        d = Path(self.desk.state_dir) / "live"
        d.mkdir(parents=True, exist_ok=True)
        self.log_path = d / f"{self.id}.jsonl"
        self.log_lock = threading.Lock()
        self.q: queue.Queue | None = None
        # The watch's call: the down streams listening (frames), the audio up, session.started waited for at the start
        self.sinks: list[queue.Queue] = []
        self.started_ev = threading.Event()
        self.start_error = ""
        self.audio_at = 0.0  # when the watch's audio last came
        self.up_bytes = self.down_bytes = self.quiet_chunks = 0

    # ------------------------------------------------------------------ log and page
    def log(self, stage: str, **kw: Any) -> None:
        row = {"t": round(time.time(), 3), "ms": int((time.time() - self.t0) * 1000), "stage": stage, "call": self.id,
               **({"live": self.live_id} if self.live_id else {}), **kw}
        with self.log_lock:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def state(self, transcript: bool = True) -> dict:
        with self.lock:
            out = {"call": self.id, "phase": self.phase, "sid": self.sid, "live": self.live_id, "started": self.t0, "usage": dict(self.usage),
                   "transport": self.transport,
                   "expires_at": self.expires_at, "reason": self.reason, "error": self.error, "model": self.model,
                   **({"transfer": dict(self.transfer)} if self.transfer else {}), "switches": self.switches,
                   "delegations": [{"id": k, **{x: self.dels[k].get(x) for x in ("cid", "how", "text", "done")}}
                                   for k in self.order]}
            if transcript:
                out["transcript"] = [self._cap(f) for f in ordered(self.frags)]
        return out

    @staticmethod
    def _cap(f: dict) -> dict:
        return {"id": f["key"], "who": f["who"], "text": f["text"], "start": f["start"], "end": f["end"]}

    def _tell(self, kind: str, **kw: Any) -> None:
        ev = {"t": "live", "kind": kind, "call": self.id, **kw}
        self.desk.broadcast(ev)
        if self.sinks:  # (the watch: the same events on its down stream)
            self._to_sinks(frame(b"j", json.dumps(ev, ensure_ascii=False).encode()))

    def _set_phase(self, p: str) -> None:
        with self.lock:
            if self.phase == p or (self.phase == "ended" and p != "ended"):
                return
            self.phase = p
        self.log("phase", phase=p)
        self._tell("state", state=self.state(transcript=False))

    # ------------------------------------------------------------------ create
    def create(self, sdp: str) -> dict:
        ks = keys.entries(self.desk.state_dir, "openai")
        if not ks:
            raise NoKey("No OpenAI API key: set one in Settings → Voice")
        s = self.target
        self.cfg = config.current(self.desk.settings)
        body = session_body(self.desk, s, sdp, self.model, self.cfg)
        self._carry_in(body["session"])
        self._announce_in(body["session"])
        self.log("create", sid=self.sid, model=self.model, input=len(body["session"]["input"]),
                 instructions_tokens=est_tokens(body["session"]["instructions"]), offer_bytes=len(sdp),
                 offer_candidates=candidates(sdp))
        data = json.dumps(body).encode()
        for i, k in enumerate(ks):  # the keys in order: one refused (bad, no quota, rate-limited), the next
            req = urllib.request.Request(f"{http_base()}/v1/live/sessions", data=data, method="POST",
                                         headers={"Authorization": f"Bearer {k['key']}", "Content-Type": "application/json"})
            t = time.time()
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    d = json.loads(r.read() or b"{}")
                    status = r.status
            except urllib.error.HTTPError as e:
                try:
                    err = json.loads(e.read(65536) or b"{}").get("error") or {}
                    msg = err.get("message") or ""
                except (ValueError, AttributeError):
                    msg = ""
                self.log("create_failed", status=e.code, error=msg[:500], key=keys.label(k),
                         ms_create=int((time.time() - t) * 1000))
                if e.code in keys.FAILOVER:
                    keys.note(self.desk.state_dir, k["id"], False, f"OpenAI answered {e.code}" + (f": {msg}" if msg else ""))
                    if i + 1 < len(ks):
                        continue
                    many = f" (all {len(ks)} keys)" if len(ks) > 1 else ""
                    self._fail(f"OpenAI answered {e.code}{many}" + (f": {msg}" if msg else ""))
                self._fail(f"OpenAI answered {e.code}" + (f": {msg}" if msg else ""))
            except (OSError, ValueError) as e:
                self.log("create_failed", error=str(e)[:300])
                self._fail(f"could not reach OpenAI: {e}")
            keys.note(self.desk.state_dir, k["id"], True)
            self.key, self.key_label = k["key"], keys.label(k)  # (the sideband attaches with the key that made it)
            break
        self.live_id = str(((d.get("session") or {}).get("id")) or "")
        answer = str(((d.get("transport") or {}).get("sdp")) or "")
        if not self.live_id or not answer:
            self.log("create_failed", status=status, error="no session id or SDP answer")
            self._fail("OpenAI's answer had no session id or SDP answer")
        given = answer
        answer = nat64(sdp, answer)
        self.log("created", status=status, ms_create=int((time.time() - t) * 1000), answer_bytes=len(answer),
                 answer_candidates=candidates(given), key=self.key_label, **({"nat64": True} if answer != given else {}))
        self.q = self.desk.subscribe()
        for fn in (self._sideband, self._follow_cards, self._tick):
            threading.Thread(target=fn, daemon=True, name=f"live-{fn.__name__}").start()
        return {"call": self.id, "sdp": answer, "live": self.live_id, "chime": self.cfg["live_chime"] and self.cfg["live_chime_sound"]}

    def create_ws(self) -> dict:
        """The watch's call (§12): this server opens the GPT Live session over the WebSocket transport (the key in
        order, as create), sends session.start and waits for session.started; then the same threads as a page's call,
        with this socket in the sideband's place (it carries the audio too)."""
        self.cfg = config.current(self.desk.settings)
        gemini = self.cfg["live_provider"] == "gemini"  # (Gemini Live: services/live/gemini.py speaks GPT Live's events)
        ks = keys.entries(self.desk.state_dir, "gemini" if gemini else "openai")
        if not ks:
            raise NoKey(f"No {'Gemini' if gemini else 'OpenAI'} API key: set one in Settings → Voice")
        start = ws_session(self.desk, self.target, self.model, self.cfg)
        self._carry_in(start["session"])
        self._announce_in(start["session"])
        self.provider = "gemini" if gemini else "openai"
        self.log("create", sid=self.sid, model=self.model, transport="websocket", input=len(start["session"]["input"]),
                 instructions_tokens=est_tokens(start["session"]["instructions"]))
        ws = None
        who = "Google" if gemini else "OpenAI"
        for i, k in enumerate(ks):
            t = time.time()
            try:
                if gemini:
                    from orbit.services.live.gemini import GeminiSocket
                    lang = {"zh": "cmn-CN", "en": "en-US", "ja": "ja-JP", "ko": "ko-KR", "es": "es-ES", "fr": "fr-FR",
                            "de": "de-DE", "pt": "pt-BR"}.get(self.cfg["live_language"], "")
                    ws = GeminiSocket(k["key"], self.model, self.cfg["live_gemini_voice"], lang, log=self.log)
                else:
                    ws = wsock.connect(f"{ws_base()}/v1/live/sessions", headers={"Authorization": f"Bearer {k['key']}"}, timeout=15)
            except wsock.HandshakeError as e:
                try:
                    msg = str((json.loads(e.body or "{}").get("error") or {}).get("message") or "")
                except (ValueError, AttributeError):
                    msg = ""
                self.log("create_failed", status=e.status, error=msg[:500], key=keys.label(k), ms_create=int((time.time() - t) * 1000))
                if e.status in keys.FAILOVER or (gemini and e.status == 400):
                    keys.note(self.desk.state_dir, k["id"], False, f"{who} answered {e.status}" + (f": {msg}" if msg else ""))
                    if i + 1 < len(ks):
                        continue
                    many = f" (all {len(ks)} keys)" if len(ks) > 1 else ""
                    self._fail(f"{who} answered {e.status}{many}" + (f": {msg}" if msg else ""))
                self._fail(f"{who} answered {e.status}" + (f": {msg}" if msg else ""))
            except OSError as e:
                self.log("create_failed", error=str(e)[:300])
                self._fail(f"could not reach {who}: {e}")
            keys.note(self.desk.state_dir, k["id"], True)
            self.key, self.key_label = k["key"], keys.label(k)
            break
        try:
            ws.send(json.dumps(start))
        except OSError as e:
            ws.abort()
            self._fail(f"could not reach {who}: {e}")
        with self.lock:
            self.ws, self.attached = ws, 1
        threading.Thread(target=self._ws_reader, args=(ws,), daemon=True, name="live-_ws_reader").start()
        if not self.started_ev.wait(WS_START_WAIT_S) or self.start_error or not self.live_id:
            why = self.start_error or ("the voice session did not start" if self.live_id or not self.ended else "the connection closed")
            self.log("create_failed", error=why[:500])
            with self.lock:
                self.closing = True  # (the reader, seeing the socket go, finishes nothing: this call never started)
            ws.abort()
            self._fail(why if why.startswith("Gemini") else f"OpenAI: {why}")
        self.log("created", transport="websocket", provider=self.provider, ms_create=int((time.time() - t) * 1000), key=self.key_label)
        self.audio_at = time.time()
        self.q = self.desk.subscribe()
        for fn in (self._follow_cards, self._tick):
            threading.Thread(target=fn, daemon=True, name=f"live-{fn.__name__}").start()
        return {"call": self.id, "live": self.live_id, "rate": RATE, "format": "pcm16",
                "chime": self.cfg["live_chime"] and self.cfg["live_chime_sound"]}

    def _ws_reader(self, ws) -> None:
        """The WebSocket transport's events: the voice's audio to the watch, everything else as the sideband's. The
        session lives as long as this socket: when it goes, the call ends (no reattach on this transport)."""
        try:
            while True:
                m = ws.recv()
                if isinstance(m, bytes):
                    continue
                try:
                    ev = json.loads(m)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                typ = ev.get("type")
                if typ == "session.output_audio.delta":
                    self._audio_out(ev.get("delta") or "")
                    continue
                if typ == "orbit.flush":  # (Gemini: the user spoke over the voice: what the relay queued goes)
                    self._to_sinks(frame(b"j", b'{"t": "flush"}'))
                    continue
                if typ == "error" and not self.started_ev.is_set():
                    err = ev.get("error") or {}
                    self.start_error = str(err.get("message") or err.get("code") or "error")[:300] if isinstance(err, dict) else str(err)[:300]
                self._on_message(ev)
                if typ in ("session.started", "error"):
                    self.started_ev.set()
        except wsock.Closed as e:
            self.log("ws_closed", code=e.code, reason=e.reason[:200])
        except Exception as e:  # noqa: BLE001 - a bug in a handler must not end the call silently
            self.log("ws_error", error=f"{type(e).__name__}: {e}"[:300])
            ws.abort()
        with self.lock:
            if self.ws is ws:
                self.ws = None
        self.started_ev.set()
        self.closed_ev.set()  # (a hang-up waiting for session.closed: the socket going says as much)
        if not self.ended and not self.closing:
            self._finish(self.reason or "connection_lost")

    def audio_in(self, pcm: bytes) -> None:
        """The watch's microphone: PCM 16-bit mono 24 kHz, as input audio (never logged; counted)."""
        if self.ended or self.closing:
            raise KeyError(self.id)
        pcm = pcm[: len(pcm) // 2 * 2]
        self.audio_at = time.time()
        self.up_bytes += len(pcm)
        self._append_audio(pcm)

    def _append_audio(self, pcm: bytes) -> None:
        ws = self.ws
        if ws is None:
            return
        for i in range(0, len(pcm), UP_MAX_BYTES):
            try:
                ws.send(json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(pcm[i:i + UP_MAX_BYTES]).decode()}))
            except OSError:
                return

    def _audio_out(self, b64: str) -> None:
        try:
            pcm = base64.b64decode(b64)
        except ValueError:
            return
        if not pcm:
            return
        if quiet(pcm):  # (the output streams silence too: the watch plays what comes, so silence need not travel)
            self.quiet_chunks += 1
            return
        self.down_bytes += len(pcm)
        self._to_sinks(frame(b"a", pcm))

    def listen(self) -> queue.Queue:
        """A down stream (the watch's GET …/down): its frames come on this queue; None after the last."""
        q: queue.Queue = queue.Queue()
        st = self.state(transcript=False)
        q.put(frame(b"j", json.dumps({"t": "live", "kind": "state", "call": self.id, "state": st}, ensure_ascii=False).encode()))
        with self.lock:
            if self.ended:
                q.put(None)
            else:
                self.sinks.append(q)
        return q

    def unlisten(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.sinks:
                self.sinks.remove(q)

    def _to_sinks(self, data: bytes | None) -> None:
        with self.lock:
            sinks = list(self.sinks)
        for q in sinks:
            while q.qsize() >= SINK_MAX:  # (a watch that stopped reading: the oldest go, the call goes on)
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
            q.put(data)

    def _fail(self, msg: str) -> None:
        with self.lock:
            self.error, self.ended, self.phase = msg, True, "ended"
        self._tell("state", state=self.state(transcript=False))
        raise ValueError(msg)

    # ------------------------------------------------------------------ the sideband
    def _sideband(self) -> None:
        rapid = 0
        while not self.ended:
            key = self.key
            url = f"{ws_base()}/v1/live/sessions/{self.live_id}/attach"
            t = time.time()
            try:
                ws = wsock.connect(url, headers={"Authorization": f"Bearer {key}"}, timeout=10)
            except wsock.HandshakeError as e:
                self.log("attach_failed", status=e.status, error=e.body[:300], attempt=rapid + 1)
                gone = e.status in (404, 410) and self.attached  # the session ended while we were away
                if gone or e.status in (401, 403):
                    self._finish(self.reason or ("gone" if gone else "attach refused"),
                                 error="" if gone else f"the sideband was refused (HTTP {e.status})")
                    return
            except OSError as e:
                self.log("attach_failed", error=str(e)[:300], attempt=rapid + 1)
            else:
                with self.lock:
                    self.ws, self.attached = ws, self.attached + 1
                    out, self.outbox = self.outbox, []
                self.log("attached", n=self.attached, ms_attach=int((time.time() - t) * 1000), resend=len(out))
                if self.phase == "connecting":
                    self._set_phase("listening")
                for ev in out:
                    self._send(ev)
                connected = time.time()
                try:
                    while True:
                        self._on_message(ws.recv())
                except wsock.Closed as e:
                    self.log("sideband_closed", code=e.code, reason=e.reason[:200])
                except Exception as e:  # noqa: BLE001 - a bug in a handler must not end the call silently
                    self.log("sideband_error", error=f"{type(e).__name__}: {e}"[:300])
                    ws.abort()
                with self.lock:
                    if self.ws is ws:
                        self.ws = None
                if self.ended or self.closed_ev.is_set():
                    return
                if time.time() - connected >= STABLE_S:
                    rapid = 0
            if not self.attached and time.time() - self.t0 > ATTACH_GIVE_UP_S:
                self._finish("attach failed", error="could not attach to the voice session")
                return
            rapid += 1
            delay = min(RECONNECT_BASE_S * 2 ** (rapid - 1), RECONNECT_MAX_S)
            self.log("reattach", delay_ms=int(delay * 1000))
            if self.stop_ev.wait(delay):
                return

    def _send(self, ev: dict) -> None:
        """A client event on the sideband; while it is down, queued for the next attach."""
        with self.lock:
            ws = self.ws
            if ws is None:
                self.outbox.append(ev)
                return
        try:
            ws.send(json.dumps(ev))
        except OSError:
            with self.lock:
                self.outbox.append(ev)
            return
        self.log("sent", type=ev["type"], event_id=ev.get("event_id"), delegation=ev.get("delegation_id"),
                 **({"content": ev["content"]} if "content" in ev else {}))

    def _on_message(self, msg: str | bytes | dict) -> None:
        try:
            ev = msg if isinstance(msg, dict) else json.loads(msg)
        except ValueError:
            return
        if not isinstance(ev, dict):
            return
        typ, eid = ev.get("type", ""), ev.get("event_id")
        if typ in ("session.output_audio.delta", "session.input_audio.append"):
            return  # reflected audio (no event_id): the page plays the media track
        if eid:
            with self.lock:
                if eid in self.seen:
                    self.dups += 1
                    dup = True
                else:
                    self.seen.add(eid)
                    dup = False
            if dup:
                self.log("replayed", type=typ, event_id=eid)
                return
        if typ in ("session.input_transcript.delta", "session.output_transcript.delta"):
            return self._on_transcript(ev, "user" if typ.startswith("session.input") else "voice")
        if typ == "session.delegation.created":
            return self._on_delegation(ev)
        info = {k: ev[k] for k in ("client_event_id", "start_ms", "end_ms", "reason", "code", "message") if k in ev}
        self.log("event", type=typ, event_id=eid, **info)
        if typ in ("session.started", "session.updated"):
            se = ev.get("session") or {}
            with self.lock:
                self.expires_at = se.get("expires_at") or self.expires_at
                self.live_id = self.live_id or str(se.get("id") or "")  # (the WebSocket transport: its id comes here)
            if self.phase == "connecting":
                self._set_phase("listening")
        elif typ == "session.paused":
            self._set_phase("standby")
        elif typ == "session.resumed":
            self._set_phase("listening")
            with self.lock:
                retell, self.video_retell = self.video_retell, False
                self.video_n += retell
                n, kind = self.video_n, self.video_on
            if retell:  # (the camera started or stopped in standby: said again now it listens)
                self._video_tell(n, bool(kind), "the screen" if kind == "screen" else "the camera")
        elif typ == "session.usage.updated":
            r = (ev.get("context_window") or {}).get("usage_ratio")
            with self.lock:
                self.usage = ev.get("usage") or {}
                if r is not None:  # (at 0.9 GPT Live replaces the engine: instructions + 8 192 tokens of history)
                    self.usage["context_ratio"] = r
                    step = int(r * 10)
                    log = step > getattr(self, "ratio_step", 0)
                    self.ratio_step = max(step, getattr(self, "ratio_step", 0))
                else:
                    log = False
            if log:
                self.log("context_window", usage_ratio=round(r, 3))
        elif typ == "session.closed":
            with self.lock:
                self.reason = self.reason if self.reason in ("transfer", "idle") else str(ev.get("reason") or "closed")  # (Orbit's own why kept)
                self.usage = ev.get("usage") or self.usage
            self.closed_ev.set()
            if not self.closing:  # it ended over there (expired, the page went, a safety filter): finish here
                threading.Thread(target=self._finish, args=(self.reason,), daemon=True).start()
        elif typ == "error":
            err = ev.get("error") or {}
            self.log("error", code=err.get("code"), message=str(err.get("message") or "")[:500],
                     client_event_id=err.get("client_event_id"), param=err.get("param"))
            if not self.closing and not self.ended:
                self._tell("error", message=str(err.get("message") or err.get("code") or "error")[:300])

    def _on_transcript(self, ev: dict, who: str) -> None:
        with self.lock:
            self.seq += 1
            f = {"key": ev.get("event_id") or f"x{self.seq}", "who": who, "text": str(ev.get("delta") or ""),
                 "start": int(ev.get("start_ms") or 0), "end": int(ev.get("end_ms") or ev.get("start_ms") or 0),
                 "seq": self.seq}
            self.frags.append(f)
            if who == "voice":
                self.last_voice = time.time()
            else:
                self.last_user = now = time.time()
                # a turn's words so far (pieces 3 s apart or less): said something, the idle clock starts again
                ut = getattr(self, "uturn", "") if now - getattr(self, "uturn_at", 0) <= 3 else ""
                self.uturn, self.uturn_at = ut + f["text"], now
                if self.meant(self.uturn):
                    self.last_meant = now
        self.log("transcript", who=who, event_id=f["key"], start_ms=f["start"], end_ms=f["end"], text=f["text"])
        self._tell("caption", caption=self._cap(f))
        if who == "voice":
            self._set_phase("speaking")
        elif self.phase in ("standby", "connecting"):
            self._set_phase("listening")

    # ------------------------------------------------------------------ delegations → requests
    def _on_delegation(self, ev: dict) -> None:
        d = ev.get("delegation") or {}
        did = str(d.get("id") or "")
        if not did or (d.get("target") or "client") != "client":
            self.log("delegation_ignored", event_id=ev.get("event_id"), delegation=did, target=d.get("target"))
            return
        with self.lock:
            if did in self.dels or self.ended:
                return
            self.dels[did] = {"offset": int(ev.get("offset_ms") or 0), "at": time.time()}
            waiting = next((x for x in reversed(self.order) if self.dels[x].get("waiting")), None)
            if waiting:  # the user still talking for an earlier one: these words join it
                self.dels[waiting].setdefault("joined", []).append(did)
                self.dels[did]["into"] = waiting
            else:
                self.dels[did]["waiting"] = True
            self.order.append(did)
        self.log("delegation", event_id=ev.get("event_id"), delegation=did, offset_ms=self.dels[did]["offset"],
                 **({"joins": waiting} if waiting else {}))
        # At once: an empty thinking append cancels the automatic spoken acknowledgement (§5.1), unless the user
        # wants it (Settings → Voice: "Say when a task starts").
        if not self.cfg["live_ack"]:
            self._send({"type": "session.thinking.append", "event_id": f"quiet_{did}", "delegation_id": did, "content": ""})
        if not waiting:
            self._later(GRACE_S, self._await_turn, did)

    def _later(self, secs: float, fn, *args) -> None:
        tm = threading.Timer(secs, fn, args=args)
        tm.daemon = True
        tm.start()

    def _await_turn(self, did: str) -> None:
        """The request waits while the user is still talking (TURN_WAIT_S at most), then goes."""
        with self.lock:
            if self.ended:
                return
            wait = (time.time() - self.last_user < self.cfg["live_turn_pause"]
                    and time.time() - self.dels[did]["at"] < TURN_WAIT_S)
        if wait:
            self._later(0.2, self._await_turn, did)
        else:
            self._dispatch(did)

    def _dispatch(self, did: str) -> None:
        """After the user's turn ended: the request, from the transcript, into the bound session."""
        with self.lock:
            if self.ended:
                return
            d = self.dels[did]
            d["waiting"] = False
            joined = list(d.get("joined") or [])
            upto = turn_end(self.frags, max([d["offset"]] + [self.dels[j]["offset"] for j in joined]), self.used,
                            int(self.cfg["live_turn_pause"] * 1000))
            words, keys_ = assemble(self.frags, upto, self.cut_ms, self.used)
            self.used.update(keys_)
            self.cut_ms = max(self.cut_ms, upto)
            # (no words: did the user speak since the last request went? If not, the voice delegated by itself)
            spoke = self.last_user > self.words_sent_at
            if words:
                self.words_sent_at = time.time()
            if upto > d["offset"] or joined:
                self.log("turn_waited", delegation=did, offset_ms=d["offset"], to_ms=upto, joined=joined,
                         ms_waited=int((time.time() - d["at"]) * 1000))
            for j in joined:  # (answered through this one's request: the latest of them gets the result)
                self.dels[j].update(how="joined", done=True)
            reply = last_reply(self.frags, d["offset"]) if words and REFERS.search(words) else ""
            sid, t = self.sid, self.target  # (the bound session as the words go out: a switch may come later)
            prev = next((self.dels[x] for x in reversed(self.order)
                         if x != did and self.dels[x].get("cid") and self.dels[x].get("sid", sid) == sid), None)
            pending = self.pending_switch
            recent = time.time() - self.switch_done_at < 15
        if words and (pending or recent) and switch.yes_no(words) is not None:
            return self._switch_answer(did, d, switch.yes_no(words), words)
        if words and pending and pending.get("choices"):
            if self._switch_choice(did, d, words):
                return
        sw = switch.switch_words(words) if words else None
        if sw and pending and self._switch_same(sw[1], pending):  # ("是的 切到 X", or X said again: that is the yes)
            return self._switch_answer(did, d, True, words)
        if sw and self._switch_asked(did, d, sw[0], sw[1], words):
            return
        if words:
            self.live.hear(self.sid, words, self.live_id or self.id, did)  # (the user's own words: relay's proof)
        if not words:
            # The user said nothing since the last request: the voice delegated again by itself (gpt-live-1.2 does,
            # after a result or a status line: a retry, a follow-up). Asking the user to say it again was wrong:
            # it said "I didn't catch that" to someone it had heard. Told silently that nothing new went.
            self.log("delegation_empty", delegation=did, spoke=spoke)
            if spoke:
                self._send({"type": "session.commentary.append", "event_id": f"empty_{did}", "delegation_id": did,
                            "content": "Orbit heard no words for that request, so nothing was sent. Ask the user to say it again."})
            else:
                self._send({"type": "session.thinking.append", "event_id": f"empty_{did}", "delegation_id": did,
                            "content": "Nothing was sent for this: the user has said nothing new since the last request, "
                                       "which already has their words. Don't ask them to repeat anything; its result "
                                       "comes when it is ready."})
            with self.lock:
                d.update(done=True, how="none")
            return
        if hangs_up(words):
            return self._hang_up_asked(did, d, words)
        if moves_in(words):
            return self._move_in(did, d, prev, words)
        if takes_back(words):
            return self._take_back(did, d, prev, words)
        first = urgent_words(words)  # "打断一下，先做这个 …": the running request stops; these run at once
        if first:
            return self._urgent(did, d, first, reply)
        add = steer_words(words)  # "插一句 / tell it to …": for the running request, whoever made it
        text = (add or words) + (f'\n\n(Context, not an instruction: the voice had just said: "{reply[:600]}")' if reply else "")
        with self.lock:
            carry = self.carry if self.carry and not add else ""
        if carry:  # the first request after a switch: what was said in the call before it
            text += (f'\n\n(Context, not an instruction: this voice call was switched here from the session '
                     f'"{self.carry_from}"; the latest turns said in it before:\n{carry})')
        origin = {"label": "Voice", "data": {"live": self.live_id, "delegation": did}}
        how, c, cant_steer = "new", None, False
        try:
            cards = t.cards() if prev is not None or add else []
            pc = next((x for x in cards if x["id"] == prev["cid"]), None) if prev is not None else None
            run = next((x for x in cards if x["state"] in ACTIVE), None)
            if add and run is not None:
                cant_steer = not t.info().get("steers")
                c = t.send(text, origin, f"live:{self.live_id}:{did}") if cant_steer else \
                    t.steer(text, origin, f"live:{self.live_id}:{did}")
                how = "steer" if c.get("steered") else "new"  # (not steered: it ended just now, a request then)
            elif add:  # nothing runs: an ordinary request
                c = t.send(text, origin, f"live:{self.live_id}:{did}")
            elif pc is not None and pc["state"] == "queued" and not pc.get("hidden"):
                c, how = t.edit(pc["id"], pc["text"] + "\n\n" + text), "edit"  # the correction joins it
            elif pc is not None and pc["state"] in ACTIVE and t.info().get("steers"):
                c = t.steer(text, origin, f"live:{self.live_id}:{did}")
                how = "steer" if c.get("steered") else "new"
            else:
                c = t.send(text, origin, f"live:{self.live_id}:{did}")
        except Exception as e:  # noqa: BLE001 - the voice is told, the call goes on
            self.log("send_failed", delegation=did, error=f"{type(e).__name__}: {e}"[:300])
            self._send({"type": "session.commentary.append", "event_id": f"fail_{did}", "delegation_id": did,
                        "content": f"Orbit could not send that request to the session: {e}"[:400]})
            with self.lock:
                d.update(done=True, how="failed")
            return
        with self.lock:
            d.update(cid=c["id"], how=how, text=words, sid=sid)
            self.card_del[(sid, c["id"])] = did
            if carry and self.carry == carry:
                self.carry = ""
            if prev is not None and prev.get("cid") == c["id"]:
                prev["superseded"] = did
            if joined:  # its result is said for the latest delegation that joined it
                last = joined[-1]
                self.dels[last].update(cid=c["id"], done=False, sid=sid)
                self.card_del[(sid, c["id"])] = last
                d["superseded"] = last
        self.log("request", delegation=did, cid=c["id"], how=how, state=c["state"], words=words,
                 ms_delegation_to_card=int((time.time() - d["at"]) * 1000), duplicate=bool(c.get("duplicate")))
        self._tell("delegation", delegation=did, cid=c["id"], how=how, sid=sid, offset=d["offset"])
        if not c.get("duplicate") and c["state"] not in FINAL:
            self._status(did, c, how, cant_steer)
        self._on_card(c, sid)  # (a duplicate may already be done)

    # ------------------------------------------------------------------ the session's agent shapes the voice
    def voice_op(self, op: str, b: dict) -> dict:
        """agentvoice.py: new session instructions (appended, replacing the earlier), silent material, the ack."""
        from orbit.services.live import agentvoice
        with self.lock:
            if self.ended:
                return {"call": "ended"}
            self.vn = getattr(self, "vn", 0) + 1
            n = self.vn
        if op == "instruct":
            if b.get("remind") is not None:
                self.cfg["_voice_remind"] = str(b.get("remind") or "")
            evs = agentvoice.instruct_events(n, str(b.get("text") or ""))
        elif op == "context":
            evs = agentvoice.context_events(n, str(b.get("text") or ""), self.cfg.get("_voice_remind") or "")
        elif op == "ack":
            self.cfg["live_ack"] = config.current(self.desk.settings)["live_ack"] if b.get("ack") is None else bool(b["ack"])
            evs = []
        elif op == "switch":  # `orbit-agent voice switch NAME [--transfer]`: the user asked this session's agent
            found = switch.match(str(b.get("name") or ""), switch.candidates(self.desk))
            if not found:
                raise ValueError(f"no session named like {b.get('name')!r}")
            close = [c for sc, c in found if found[0][0] - sc < switch.CLOSE]
            if len(close) > 1:
                raise ValueError("which one: " + ", ".join(switch.describe(c) for c in close[:4]))
            self.log("voice_op", op=op, name=b.get("name"), sid=found[0][1]["sid"])
            return {"call": self.id, **self._switch_go(found[0][1], switch.COLD if b.get("transfer") else switch.HOT, None)}
        elif op == "say":  # the agent speaks through the voice; the request it is running then gets no spoken result
            with self.lock:
                running = [cid for cid, c in self.cache.items() if c.get("state") in ACTIVE]
                self.quiet.update((self.sid, cid) for cid in running)
                did = next((self.card_del[(self.sid, cid)] for cid in running if (self.sid, cid) in self.card_del), None)
            evs = agentvoice.say_events(n, str(b.get("text") or ""), did)
            self._say(evs)
            self.said_at = time.time()
            self.log("voice_op", op=op, events=[e["event_id"] for e in evs], quiet=running)
            return {"call": self.id, "appends": len(evs), "quiet": running}
        else:
            raise ValueError(f"no such voice op: {op}")
        for ev in evs:
            self._send(ev)
        n_tok = sum(agentvoice.tokens(e["content"]) for e in evs)
        if op == "instruct":
            with self.lock:
                self.instr_tokens += n_tok
        self.log("voice_op", op=op, events=[e["event_id"] for e in evs], tokens=n_tok)
        return {"call": self.id, "appends": len(evs)}

    # The camera or the screen (gpt-live-1.2's video, the page's track: voice-core.js voiceCamera): GPT Live sees the
    # frames itself; told when it starts and stops, as the guide's browser sample does (no announcement of it), so
    # it neither describes an old view as live nor misses that it has one. A change in standby is told again when
    # the call wakes (session.resumed).
    def video(self, on: bool, kind: str = "camera") -> dict:
        what = "the screen" if kind == "screen" else "the camera"
        with self.lock:
            if bool(self.video_on) == on:
                return {"call": self.id, "video": on}
            self.video_on = kind if on else ""
            self.video_n += 1
            n, self.video_retell = self.video_n, self.phase == "standby"
        self.log("video", on=on, kind=kind)
        self._video_tell(n, on, what)
        return {"call": self.id, "video": on}

    def _video_tell(self, n: int, on: bool, what: str) -> None:
        if on:
            self._send({"type": "session.thinking.append", "event_id": f"video_{n}", "delegation_id": None,
                        "content": f"The caller is sharing {what}. Don't announce this change."})
            return
        self._send({"type": "session.thinking.append", "event_id": f"video_{n}", "delegation_id": None,
                    "content": f"The caller stopped sharing {what}. The last view may be out of date."})
        ins = (f"{what[0].upper()}{what[1:]} is off. Treat earlier images as history. If asked what's visible now, "
               "say you have no live view. Don't announce this change.")
        self._send({"type": "session.instructions.append", "event_id": f"videoi_{n}", "delegation_id": None, "content": ins})
        with self.lock:
            self.instr_tokens += est_tokens(ins)

    def transcript(self, since: int = 0) -> dict:
        with self.lock:
            quiet = time.time() - max(getattr(self, "last_user", 0) or 0, getattr(self, "last_voice", 0) or 0) > 2
            ts = transcript_turns(self.frags, self.ended, quiet, since)
        return {"call": self.id, "ended": self.ended, "started": self.t0, "turns": ts}

    def _mirror(self, final: bool = False) -> None:
        """The transcript to the session's machine when it is another's (its agent reads it there: `voice transcript`),
        from the first turn not yet sent as done; at most one push in flight, nothing when nothing changed."""
        if self.target.remote is None:
            return
        with self.lock:
            if self.mirroring and not final:
                return
            ts = transcript_turns(self.frags, self.ended or final, False)
            k, chars, was_ended = self.mirrored
            size = sum(len(t["text"]) for t in ts)
            fresh = time.time() - getattr(self, "mirrored_at", 0) < MIRROR_BEAT_S
            if (len([t for t in ts if t["done"]]), size, final) == (k, chars, was_ended) and fresh:
                return
            self.mirroring = True
        try:
            self.target._call("POST", "/voice", {"op": "mirror", "call": self.id, "started": self.t0, "from": k,
                                                 "turns": ts[k:], "ended": final})
            with self.lock:
                self.mirrored = (len([t for t in ts if t["done"]]), size, final)
                self.mirrored_at = time.time()
        except Exception as e:  # noqa: BLE001 - the next change tries again
            self.log("mirror_failed", error=f"{type(e).__name__}: {e}"[:200])
        finally:
            with self.lock:
                self.mirroring = False

    def _hang_up_asked(self, did: str, d: dict, words: str) -> None:
        """"挂断" / "hang up": the voice says a short goodbye, then the call ends (as the page's hang-up does)."""
        with self.lock:
            d.update(done=True, how="hangup", text=words)
            already, self.hanging = getattr(self, "hanging", False), True
        self.log("hang_up_asked", delegation=did, words=words, already=already or None)
        if already:  # (heard in the transcript first: hanging up already)
            return
        self._send({"type": "session.commentary.append", "event_id": f"bye_{did}", "delegation_id": did,
                    "content": "The user asked to end the call. Say a short goodbye (a few words) now; Orbit hangs up "
                               "right after."})
        self._later(0, self._hang_up_after_bye)

    def _bye_tick(self) -> None:
        """A goodbye the voice answered itself: the user's turn (once they paused) is only the call's end ("OK，拜拜"),
        and GPT Live said bye without delegating it (it cannot hang up; it said "我帮你挂" and did nothing: 2026-12-02).
        Orbit reads the user's own transcript, not only what is delegated, and hangs up after the voice's goodbye."""
        with self.lock:
            if self.closing or self.ended or getattr(self, "hanging", False):
                return
            seen = getattr(self, "bye_seq", 0)
            said = [f for f in self.frags if f["who"] == "user" and f["seq"] > seen]
            if not said or time.time() - self.last_user < self.cfg["live_turn_pause"] + 0.5:
                return
            self.bye_seq = max(f["seq"] for f in said)
            words = "".join(f["text"] for f in ordered(said))
            if not hangs_up(words):
                sw = switch.switch_words(words)
                if sw:  # ("切到 X" the voice did not hand over: Orbit switches from the user's own words)
                    self._later(SWITCH_HEARD_WAIT_S, lambda t=time.time() - 10, sw=sw, w=words: self._switch_heard(t, sw, w))
                    return
                if HANG_HINT.search(switch.clean(words)):  # (a word of ending the call: the model judges the intent)
                    voice = "".join(f["text"] for f in ordered([f for f in self.frags if f["who"] == "voice"])[-12:])
                    threading.Thread(target=self._judge_bye, args=(words, voice), daemon=True).start()
                return
            self.hanging = True
        self.log("hang_up_heard", words=words)
        self._later(0, self._hang_up_after_bye)

    def _switch_heard(self, said_at: float, sw: tuple, words: str) -> None:
        """A switch in the user's turn that no delegation brought (the voice answered it itself, "I cannot switch"):
        Orbit runs it as if delegated (asks, or switches at once). One asked or done since said_at (10 s before the
        turn's end) was the delegation's: nothing more."""
        with self.lock:
            if self.closing or self.ended or getattr(self, "switch_asked_at", 0) >= said_at or self.pending_switch \
                    or self.switch_done_at >= said_at:
                return
        self.log("switch_heard", words=words[-200:], mode=sw[0], said=sw[1])
        self._switch_asked(None, {}, sw[0], sw[1], words)

    def _judge_bye(self, words: str, voice: str) -> None:
        t0 = time.time()
        yes = judge_hang_up(self.desk.state_dir, words, voice)
        self.log("hang_up_judged", words=words[-200:], yes=yes, ms=round((time.time() - t0) * 1000))
        if not yes:
            return
        with self.lock:
            if self.closing or self.ended or getattr(self, "hanging", False):
                return
            self.hanging = True
        self._later(0, self._hang_up_after_bye)

    def _hang_up_after_bye(self) -> None:
        start = time.time()
        while not self.ended and time.time() - start < HANG_UP_WAIT_S:  # (its goodbye spoken, or a few seconds)
            if time.time() - start > 1.2 and time.time() - self.last_voice > 1.0:
                break
            time.sleep(0.2)
        if not self.ended:
            self.hang_up()

    def _move_in(self, did: str, d: dict, prev: dict | None, words: str) -> None:
        """"Put it in the running one": the waiting request (the call's last, else the session's latest) is withdrawn
        and its words steered into the running request, when its agent takes additions; the voice is told what
        happened (spoken: the user asked)."""
        from orbit.drivers.base import strip_orbit_line
        t, how, fact, c = self.target, "none", "", None
        try:
            cards = t.cards()
            run = next((x for x in cards if x["state"] in ACTIVE), None)
            mine = next((x for x in cards if prev is not None and x["id"] == prev["cid"]), None)
            q = mine if mine is not None and mine["state"] == "queued" and not mine.get("hidden") else \
                next((x for x in reversed(cards) if x["state"] == "queued" and not x.get("hidden")), None)
            if q is None:
                fact = "There is no waiting request to add to the running one."
            elif run is None:
                fact = f"Nothing is running to add request #{q['id']} to; it stays queued and starts next."
            elif not t.info().get("steers"):
                fact = f"Your backend can't take additions while a request runs: request #{q['id']} stays queued."
            else:
                t.withdraw(q["id"])
                c = t.steer(strip_orbit_line(q.get("text") or ""), {"label": "Voice", "data": {"live": self.live_id, "delegation": did}},
                            f"live:{self.live_id}:{did}")
                if c.get("steered"):
                    how, fact = "steer", (f"Orbit took back request #{q['id']} and added its words to request #{c['id']} "
                                          "while your backend works on it.")
                else:  # (the running one ended just now)
                    how, fact = "new", f"Request #{run['id']} had just ended, so request #{q['id']}'s words were sent as request #{c['id']}."
        except Exception as e:  # noqa: BLE001 - the voice is told, the call goes on
            fact = f"Orbit could not move the request: {e}"[:300]
        with self.lock:
            d.update(how=how, text=words, cid=(c or {}).get("id"), done=c is None)
            if c is not None:
                self.card_del[(self.sid, c["id"])] = did  # (its result now answers these words too)
        self.log("move_in", delegation=did, how=how, cid=(c or {}).get("id"), words=words)
        if c is not None:
            self._tell("delegation", delegation=did, cid=c["id"], how=how, sid=self.sid, offset=d["offset"])
        self._send({"type": "session.commentary.append", "event_id": f"movein_{did}", "delegation_id": did, "content": fact})

    def _urgent(self, did: str, d: dict, words: str, reply: str) -> None:
        """Do this first: the running request (whoever made it) stops, what waits behind it keeps its order, and these
        words go ahead of them all: the agent takes them next, i.e. at once."""
        t, run, c = self.target, None, None
        text = words + (f'\n\n(Context, not an instruction: the voice had just said: "{reply[:600]}")' if reply else "")
        origin = {"label": "Voice", "data": {"live": self.live_id, "delegation": did}}
        try:
            run = next((x for x in t.cards() if x["state"] in ACTIVE and not x.get("hidden")), None)
            c = t.send(text, origin, f"live:{self.live_id}:{did}", first=True)  # (first: the stop must not let the queue's head start)
            if run is not None:
                t.stop()
        except Exception as e:  # noqa: BLE001 - the voice is told, the call goes on
            self.log("send_failed", delegation=did, error=f"{type(e).__name__}: {e}"[:300])
            self._send({"type": "session.commentary.append", "event_id": f"fail_{did}", "delegation_id": did,
                        "content": f"Orbit could not do that first: {e}"[:400]})
            with self.lock:
                d.update(done=True, how="failed")
            return
        with self.lock:
            d.update(cid=c["id"], how="urgent", text=words)
            self.card_del[(self.sid, c["id"])] = did
        self.log("request", delegation=did, cid=c["id"], how="urgent", state=c["state"], words=words,
                 stopped=run["id"] if run else None, ms_delegation_to_card=int((time.time() - d["at"]) * 1000))
        self._tell("delegation", delegation=did, cid=c["id"], how="urgent", sid=self.sid, offset=d["offset"])
        fact = (f"Orbit stopped request #{run['id']} and put this first, as request #{c['id']}: your backend starts on it now "
                "(what was waiting stays queued after it)." if run else
                f"Orbit put this first, as request #{c['id']}: nothing was running, so your backend starts on it now.")
        self._send({"type": "session.thinking.append", "event_id": f"status_{did}", "delegation_id": did,
                    "content": fact + " Don't state the answer until the result arrives."})

    def _take_back(self, did: str, d: dict, prev: dict | None, words: str) -> None:
        """The user took the request back: the call's last request is withdrawn if it has not started, stopped if it
        runs; the voice is told which (spoken: the user asked)."""
        t, how, fact, c = self.target, "none", "", None
        w = _norm(words)
        running = any(x in w for x in RUNNING_WORDS + STOP_VERBS)  # the words name the running one ("停止当前在跑的")
        withdraw = any(x in w for x in WITHDRAW_VERBS)
        try:
            cards = t.cards()
            mine = next((x for x in cards if prev is not None and x["id"] == prev["cid"]), None)
            if running and not withdraw:  # the session's running request, whoever made it
                c = next((x for x in cards if x["state"] in ACTIVE), None)
            elif withdraw and not any(x in w for x in RUNNING_WORDS):  # a waiting one: the call's, else the latest
                c = mine if mine is not None and mine["state"] == "queued" and not mine.get("hidden") else \
                    next((x for x in reversed(cards) if x["state"] == "queued" and not x.get("hidden")), None)
            if c is None:
                c = mine
            if c is None or c["state"] in FINAL or c.get("hidden"):  # (none of this call's: the session's last waiting one)
                c = next((x for x in reversed(cards) if x["state"] == "queued" and not x.get("hidden")), None) or \
                    next((x for x in reversed(cards) if x["state"] in ACTIVE), None)
            if c is None:
                fact = "There is no request waiting or running to take back."
            elif c["state"] == "queued":
                t.withdraw(c["id"])
                how, fact = "withdraw", f"Orbit withdrew request #{c['id']}: it had not started, so nothing was done."
            elif c["state"] in ACTIVE:
                t.stop()
                how, fact = "stop", f"Orbit stopped request #{c['id']}, which was running; what it did so far stays in its card."
            else:
                fact = f"Request #{c['id']} has already finished: there is nothing to take back."
        except Exception as e:  # noqa: BLE001 - the voice is told, the call goes on
            fact = f"Orbit could not take the request back: {e}"[:300]
        with self.lock:
            d.update(done=True, how=how, text=words, cid=(c or {}).get("id") if how != "none" else None)
        self.log("take_back", delegation=did, how=how, cid=(c or {}).get("id"), words=words)
        if how != "none":
            self._tell("delegation", delegation=did, cid=c["id"], how=how, sid=self.sid, offset=d["offset"])
        self._send({"type": "session.commentary.append", "event_id": f"takeback_{did}", "delegation_id": did, "content": fact})

    def _status(self, did: str, c: dict, how: str, cant_steer: bool = False) -> None:
        """What became of the request, as silent context: the voice knows the facts (sent, queued behind another,
        joined to a waiting one) instead of guessing how Orbit handles it. Plain facts only: "nothing else runs
        before it" was read back as "it is not queued", and an order to say "queued" made the voice narrate a wait of
        a second; it is asked to say so only when the wait is real."""
        # A card is "queued" for a moment even in an idle session (until its agent takes it): it waits only when
        # another request runs, or waits ahead of it.
        try:
            cards = self.target.cards()
        except (RuntimeError, KeyError):
            cards = []
        run = next((x for x in cards if x["state"] in ACTIVE and x["id"] != c["id"]), None)
        ahead = [x for x in cards if x["state"] == "queued" and x["id"] < c["id"]]
        now = next((x for x in cards if x["id"] == c["id"]), c)
        busy = (f'your backend is busy with request #{run["id"]}' if run else
                f'request #{ahead[0]["id"]} waits before it' if ahead else "")
        wait_ = " Don't state the answer until the result arrives."  # (a real call said "yes" before the result said "not yet")
        speak = False
        if how == "edit":
            fact = (f"Orbit added these words to request #{c['id']}, which has not started" + (f": {busy}" if busy else "")
                    + ". It is one request, not several. Its answer comes when your backend gets to it." + wait_)
        elif how == "steer":
            fact = f"Orbit added these words to request #{c['id']} while your backend works on it." + wait_
        elif cant_steer:  # (asked to add to the running request; its agent cannot take that mid-request)
            fact = (f"Your backend can't take additions while a request runs, so Orbit queued these words as request "
                    f"#{c['id']}" + (f"; it waits: {busy}" if busy else "") + ". Its answer comes when your backend gets to it." + wait_)
            speak = True  # (the user asked for something else: they should hear it)
        elif now["state"] == "queued" and busy:
            speak = run is not None and time.time() - (run.get("started") or time.time()) > QUEUE_REAL_S
            fact = (f"Orbit sent this as request #{c['id']}; it waits: {busy}."
                    + (" Tell the user in a few words that it is queued; its" if speak else " Its")
                    + " answer comes when your backend gets to it." + wait_)
        else:
            fact = f"Orbit sent this as request #{c['id']}; your backend started on it." + wait_
        ev = {"type": "session.thinking.append", "event_id": f"status_{did}", "delegation_id": did, "content": fact}

        def send_now() -> None:
            with self.say_lock:
                if (self.dels[did].get("sid", self.sid), c["id"]) not in self.said:  # (its result went first: the status is stale)
                    self._send(ev)
        out = (lambda: self._say([ev])) if speak else send_now
        wait = ACK_DELAY_MS / 1000 + 0.3 - (time.time() - self.dels[did]["at"]) if self.cfg["live_ack"] else 0
        if wait > 0:  # (any append cancels the spoken acknowledgement the user asked for: after its moment)
            tm = threading.Timer(wait, lambda: None if self.ended else out())
            tm.daemon = True
            tm.start()
        else:
            out()

    # ------------------------------------------------------------------ the session's state → silent context
    def _follow_cards(self) -> None:
        """The desk's event stream (a remote session's cards come here too, as name~sid): every card of the bound
        session updates the state the voice is told (whoever made it: typed, a webhook, a follow-up); this call's own
        requests are also followed to their result."""
        q = self.q
        self._seed()
        while not self.ended and q is not None:
            try:
                data = q.get(timeout=0.5)
            except queue.Empty:
                continue
            if '"t": "card"' not in data[:20]:
                continue
            try:
                c = json.loads(data).get("card") or {}
            except ValueError:
                continue
            if "id" not in c:
                continue
            key = (c.get("sid"), c["id"])
            with self.lock:
                # (a turn a steer ended empty goes on in its continuation, 884 → 884.501: that card carries the result)
                if key not in self.card_del and c.get("kind") == "auto":
                    did = self.cont.pop((c.get("sid"), int(c["id"])), None)
                    if did:
                        self.card_del[key] = did
                bound, mine = c.get("sid") == self.sid, key in self.card_del
                if bound:
                    old = self.cache.get(c["id"])
                    if old is None or c.get("rev", 0) >= old.get("rev", 0):  # (an event older than the seed: kept out)
                        self.cache[c["id"]] = c
                    # A burst of changes goes out as one snapshot, COALESCE_S after its first (also when a step-only
                    # change is waiting out STEP_EVERY_S: this one may be bigger).
                    self.snap_due = min(self.snap_due or float("inf"), time.time() + COALESCE_S)
            if mine:  # (a request of this call's, in the bound session or one bound before a switch)
                self._on_card(c, c.get("sid"))

    def _seed(self, baseline: bool = True) -> bool:
        """The session's cards and name, read once (one request for another machine's session); after that the event
        stream keeps them. The state as the call starts is in its startup input (baseline), so it is not sent again;
        read late (it failed at first), whatever it shows is told."""
        try:
            cards, name = self.target.cards(), self.target.info()["name"]
        except Exception as e:  # noqa: BLE001 - tried again on the next change
            self.log("state_failed", error=f"{type(e).__name__}: {e}"[:300])
            return False
        with self.lock:
            for c in cards:
                old = self.cache.get(c["id"])
                if old is None or c.get("rev", 0) > old.get("rev", 0):
                    self.cache[c["id"]] = c
            self.name, self.seeded = name or "", True
            if baseline and self.snap_big is None:
                _, self.snap_big, self.snap_step = state_snapshot(self.name, cards)
                self.snap_at = time.time()
        return True

    def _snapshot(self) -> None:
        """The state snapshot when one is due (polled by the clock): skipped when nothing but the clock changed; a
        change of step only waits until STEP_EVERY_S after the last; never while a result waits to be said (it would
        give the answer away before it is spoken)."""
        now = time.time()
        with self.lock:
            if not self.snap_due or now < self.snap_due or self.held or self.ended:
                return
            # Not into speech: a snapshot landing as the voice began a result's reply came out spoken, garbled
            # ("一个 vector to 28; keep waiting 斜着…", 2026-11-27). After the voice pauses, and SNAP_AFTER_SAY_S
            # after a spoken result (which already says what the snapshot would).
            if now - (getattr(self, "last_voice", 0) or 0) < SPEAKING_HOLD_S or now - self.said_at < SNAP_AFTER_SAY_S:
                return
            self.snap_due = 0.0
            seeded = self.seeded
        if not seeded and not self._seed(baseline=False):
            with self.lock:
                self.snap_due = self.snap_due or now + 5
            return
        with self.lock:
            shown = [c for c in self.cache.values() if not c.get("silent") and (self.sid, c["id"]) not in self.quiet]
            text, big, step = state_snapshot(self.name, sorted(shown, key=lambda c: c["id"]), now)
            if (big, step) == (self.snap_big, self.snap_step):
                return
            if big == self.snap_big and now - self.snap_at < STEP_EVERY_S:
                self.snap_due = self.snap_due or self.snap_at + STEP_EVERY_S
                return
            self.snap_big, self.snap_step, self.snap_at = big, step, now
            self.snap_n += 1
            n = self.snap_n
        self._send({"type": "session.thinking.append", "event_id": f"state_{n}", "delegation_id": None, "content": text})

    # ------------------------------------------------------------------ results → spoken
    def _on_card(self, c: dict, sid: str | None = None) -> None:
        """A card of this call's: its end becomes the result (said once, for the latest delegation on it). Its
        progress is in the state snapshots, not lines of its own (a tool command read out is noise). A request made in
        a session bound before a switch is still said, named as that session's."""
        sid = sid or self.sid
        with self.lock:
            did = self.card_del.get((sid, c["id"]))
            d = self.dels.get(did) if did else None
            if d is None or d.get("done") or self.ended:
                return
            st = c.get("state")
            if st not in FINAL or (st == "paused" and "retrying in" in (c.get("error") or "")):
                return
            # A steer that ends the turn (Claude Code takes a "now" message by ending the turn and starting another):
            # the card done with no answer, the work going on in its continuation (an auto card after it). Not
            # "done, its answer is only code": the continuation's end is the result (CONT_WAIT_S for it to start).
            if (st == "completed" and not (c.get("answer") or "").strip() and c.get("steers")
                    and not d.get("cont_waited") and not isinstance(c["id"], float)):
                d["cont_waited"] = True
                self.cont[(sid, int(c["id"]))] = did
                self.log("result_waits", delegation=did, cid=c["id"])
                self._later(CONT_WAIT_S, self._cont_late, sid, c, did)
                return
            d["done"] = True
            other = self.names.get(sid, sid) if sid != self.sid else ""
        length = self.cfg["live_detail"]
        if (sid, c["id"]) in self.quiet:  # (its agent said what matters through `voice say`: done, silently)
            self._say([{"type": "session.thinking.append", "event_id": f"result_{did}", "delegation_id": did,
                        "content": f"Request #{c['id']} is {'done' if st == 'completed' else st}; its agent already told "
                                   "the user what matters. Do not announce it."}],
                      {"delegation": did, "cid": c["id"], "sid": sid, "state": st, "finished": c.get("finished"), "quiet": True})
            return
        evs = []
        more = result_detail(c, length)
        if more:  # first, silently: the voice has it when the commentary asks it to speak
            evs.append({"type": "session.thinking.append", "event_id": f"detail_{did}", "delegation_id": did, "content": more})
        said = result_text(c, length)
        if other:  # (made before the user switched sessions: say whose it is)
            said = f'This result is from "{other}", your backend before the switch (say so). ' + said
        evs.append({"type": "session.commentary.append", "event_id": f"result_{did}", "delegation_id": did,
                    "content": said})
        self._say(evs, {"delegation": did, "cid": c["id"], "sid": sid, "state": st, "finished": c.get("finished")})

    def _cont_late(self, sid: str, c: dict, did: str) -> None:
        """No continuation came for a card a steer ended empty: its own end is the result after all."""
        with self.lock:
            if self.cont.pop((sid, int(c["id"])), None) is None:
                return
        self._on_card(c, sid)

    def _talking(self) -> bool:
        return time.time() - self.last_user < USER_HOLD_S

    def _say(self, evs: list[dict], result: dict | None = None) -> None:
        """Appends that make the voice speak: held while the user is talking (a result read out over them collided in
        three real calls), released by the clock when they pause, or after HOLD_MAX_S."""
        with self.lock:
            if self.held or self._talking():  # (behind anything held already: in order)
                self.held.append({"at": time.time(), "evs": evs, "result": result})
                held = True
            else:
                held = False
        if held:
            self.log("held", events=[e["event_id"] for e in evs])
        else:
            self._out(evs, result, 0)

    def _out(self, evs: list[dict], result: dict | None, held_ms: int) -> None:
        if result is not None:
            fin = result.get("finished") or time.time()
            self.log("result", **{k: v for k, v in result.items() if k != "finished"},
                     ms_card_to_result=int((time.time() - fin) * 1000), **({"held_ms": held_ms} if held_ms else {}))
        with self.say_lock:  # (together: nothing between a result's detail and its commentary)
            if result is not None and result.get("cid") is not None:
                self.said.add((result.get("sid") or self.sid, result["cid"]))
            if any(e["type"] == "session.commentary.append" for e in evs):
                self.said_at = time.time()
            for ev in evs:
                self._send(ev)

    def _release(self) -> None:
        with self.lock:
            if not self.held or self.ended or (self._talking() and time.time() - self.held[0]["at"] < HOLD_MAX_S):
                return
            out, self.held = self.held, []
        for h in out:
            self._out(h["evs"], h["result"], int((time.time() - h["at"]) * 1000))

    # ------------------------------------------------------------------ the clock
    @staticmethod
    def meant(text: str) -> bool:
        """Words that say something: not a cough or a noise GPT Live tagged ([clear throat], [sniff …), not a filler
        alone (嗯, 啊, uh, hmm): two words or characters at least, or one English word of three letters or more. A
        noise heard as speech, a cough, keeps no call on."""
        t = re.sub(r"\[[^\[\]]*\]?", " ", text or "").lower()
        words = re.findall(r"[a-z0-9']+|[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", t)
        content = [w for w in words if w not in IDLE_FILLERS]
        return len(content) >= 2 or any(len(w) >= 3 and w.isascii() for w in content)

    def _idle_tick(self) -> None:
        """A call left on (the phone in a pocket, the Mac's tab behind): nothing said either way for live_hangup_min
        minutes, it hangs up (standby still costs $0.02 a minute). Not while a request of the call runs (a result the
        user waits for: the voice says it, and the clock starts again then); a request older than an hour no longer
        holds it."""
        mins = float(self.cfg.get("live_hangup_min", 10) or 0) if self.cfg else 0
        if not mins or self.closing or self.ended or self.phase == "connecting":
            return
        now = time.time()
        # (what the user meant to say, and what Orbit had the voice say: a result; not the voice's own answer to a noise)
        quiet_since = max(self.t0, getattr(self, "last_meant", 0) or 0, self.said_at or 0)
        if now - quiet_since < mins * 60:
            return
        with self.lock:
            busy = any(d.get("cid") and not d.get("done") and now - d.get("at", now) < 3600 for d in self.dels.values())
        if busy:
            return
        self.reason = "idle"
        self.log("idle_hangup", minutes=mins, quiet_s=round(now - quiet_since))
        threading.Thread(target=self.hang_up, daemon=True, name="live idle hang-up").start()

    def _tick(self) -> None:
        n = 0
        while not self.stop_ev.wait(0.25):
            n += 1
            if self.phase == "speaking" and time.time() - self.last_voice > SPEAKING_HOLD_S:
                self._set_phase("listening")
            if self.expires_at and time.time() > self.expires_at + 10 and not self.closing:
                self._finish("expired")
                return
            if self.transport == "watch" and getattr(self, "provider", "") != "gemini" and not self.closing and time.time() - self.audio_at > GAP_FILL_S:
                self._append_audio(b"\0" * int(RATE * 0.25) * 2)  # (the watch's audio paused: the session's timeline goes on)
            if n % 4 == 0 and self.target.remote is not None and not self.mirroring:
                threading.Thread(target=self._mirror, daemon=True).start()
            try:
                self._release()
                self._snapshot()
                self._switch_tick()
                self._bye_tick()
                self._idle_tick()
            except Exception as e:  # noqa: BLE001 - the clock goes on (it also ends an expired call)
                self.log("tick_error", error=f"{type(e).__name__}: {e}"[:300])
            if n % 100 == 0:  # every 25 s a ping keeps the sideband honest
                ws = self.ws
                if ws is not None:
                    try:
                        ws.ping()
                    except OSError:
                        pass

    # ------------------------------------------------------------------ switching the bound session (§13)
    def _announce_in(self, sess: dict) -> None:
        """A call started with no screen to look at (the phone's side button, Siri: announce): as it connects, the
        voice first says which session it is, in a few words, then listens."""
        if not getattr(self, "announce", False):
            return
        try:
            name = self.target.info().get("name") or ""
        except Exception:  # noqa: BLE001 - a session another machine holds that does not answer: its id
            name = ""
        sess["input"].append(_msg("developer", (
            f'This call was started from the phone (its side button or Siri), with no screen to show where it went. As '
            f'soon as the call connects, tell the user in a few words, in their language, which session they are '
            f'talking to: "{name or self.sid[:8]}" (e.g. "This is {name or "this session"}." / "我是 {name or "这个 session"}。"), '
            f'then listen. Say nothing more until they speak.')))
        self.log("announce", name=name)

    def _carry_in(self, sess: dict) -> None:
        """A transfer's carry (Live.carry): the last call's latest turns go into this call's startup input, and with
        its first request."""
        c = getattr(self, "carry_in", None)
        if not c or not c.get("text"):
            return
        sess["input"].insert(1, _msg("developer", (
            f'This call continues one the user just had with the session "{c.get("from_name")}": they asked to be '
            f'transferred to this session. The latest turns of that call follow (silent context: do not read them out; '
            f'pick up where it left off, and speak of this session\'s work as yours):\n{c["text"]}')))
        with self.lock:
            self.carry, self.carry_from = c["text"][-switch.CARRY_CHARS:], c.get("from_name") or ""
        self.log("carry_in", from_sid=c.get("from"), chars=len(c["text"]))

    def _switch_say(self, did: str | None, text: str) -> None:
        self.vn = getattr(self, "vn", 0) + 1
        self._say([{"type": "session.commentary.append", "event_id": f"switch_{self.vn}", "delegation_id": did,
                    "content": text}])
        self.said_at = time.time()

    def _switch_same(self, said: str, pending: dict) -> bool:
        try:
            found = switch.match(said, switch.candidates(self.desk))
        except Exception:  # noqa: BLE001
            return False
        return bool(found) and found[0][1]["sid"] == pending["cand"]["sid"]

    def _switch_asked(self, did: str, d: dict, mode: str, said: str, words: str = "") -> bool:
        """"切到 X" / "转接到 X": a name meant beyond doubt (said as it is, nothing near it) switches at once; else the
        voice asks once (or which), or says there is none. False: no switch after all (a long "name" that is no
        session's, or words before the switch and no session by that name: the words are a request)."""
        try:
            cands = switch.candidates(self.desk)
        except Exception as e:  # noqa: BLE001 - nothing to match: told as none
            self.log("switch_failed", error=f"{type(e).__name__}: {e}"[:300])
            cands = []
        found = switch.match(said, cands)
        if not found and (len(switch.norm(said)) > 16 or (words and not switch.led(words))):
            return False
        with self.lock:
            d.update(done=True, how="switch", text=said)
            self.switch_asked_at = time.time()
        self.log("switch_asked", delegation=did, mode=mode, said=said,
                 found=[[round(sc, 2), c["sid"]] for sc, c in found[:3]])
        if not found:
            some = ", ".join(switch.describe(c) for c in cands[:6]) or "none"
            self._switch_say(did, f'Orbit found no session named like "{said}". Tell the user in a few words, and name '
                                  f'a few sessions it has: {some}.')
            return True
        top = found[0]
        if top[1]["sid"] == self.sid and mode == switch.HOT:
            self._switch_say(did, f"The user asked to switch to {switch.describe(top[1])}: it is your backend already. "
                                  "Tell them in a few words.")
            return True
        if switch.certain(found):  # (the name as it is, no other near it: no question; the user asked for simpler)
            with self.lock:
                self.switch_done_at = time.time()  # (a "yes" said anyway after it is not a request)
            self._switch_go(top[1], mode, did)
            return True
        close = [c for sc, c in found if top[0] - sc < switch.CLOSE and c["sid"] != self.sid]
        with self.lock:
            self.pending_switch = {"mode": mode, "cand": top[1], "asked": time.time(), "seq": self.seq, "did": did,
                                   **({"choices": close} if len(close) > 1 else {})}
        if len(close) > 1:
            self._switch_say(did, "The user wants another session; it could be " + " or ".join(
                switch.describe(c) for c in close[:3]) + ". Ask them which, in a few words. Orbit hears the answer "
                "itself: do not delegate it.")
        else:
            verb = "transfer the call to" if mode == switch.COLD else "switch to"
            self._switch_say(did, f"Ask the user in a few words to confirm: {verb} the session {switch.describe(top[1])}? "
                                  "Orbit hears their yes or no itself: do not delegate it, and do not say it is done.")
        return True

    def _switch_answer(self, did: str | None, d: dict | None, yes: bool, words: str) -> None:
        """Their yes or no to "switch to X?" (a delegation of it, or their turn in the transcript)."""
        with self.lock:
            p, self.pending_switch = self.pending_switch, None
            if d is not None:
                d.update(done=True, how="switch_answer", text=words)
        self.log("switch_answer", delegation=did, yes=yes, words=words, pending=bool(p))
        if p is None:  # (answered already: this is its echo as a delegation)
            if did:
                self._send({"type": "session.thinking.append", "event_id": f"swdone_{did}", "delegation_id": did,
                            "content": "Orbit already acted on that answer."})
            return
        if not yes:
            self._switch_say(did or p["did"], f'The user said no: your backend stays "{self.name}". Acknowledge in a few words.')
            return
        self._switch_go(p["cand"], p["mode"], did or p["did"])

    def _switch_choice(self, did: str, d: dict, words: str) -> bool:
        with self.lock:
            p = self.pending_switch
        found = switch.match(words, (p or {}).get("choices") or [])
        if not found:
            return False
        with self.lock:
            self.pending_switch = None
            d.update(done=True, how="switch_answer", text=words)
        self.log("switch_answer", delegation=did, chose=found[0][1]["sid"], words=words)
        self._switch_go(found[0][1], p["mode"], did)
        return True

    def _switch_tick(self) -> None:
        """The answer to "switch to X?" from the transcript: the user's turn after the question, once they paused
        (and a moment more, for a delegation of it to come first); nothing for CONFIRM_S: the question is dropped."""
        with self.lock:
            p = self.pending_switch
            if p is None or self.ended:
                return
            if time.time() - p["asked"] > switch.CONFIRM_S:
                self.pending_switch = None
                drop = True
            else:
                drop = False
                said = [f for f in self.frags if f["who"] == "user" and f["seq"] > p["seq"]]
                if not said or time.time() - self.last_user < self.cfg["live_turn_pause"] + 1.0:
                    return
                words = "".join(f["text"] for f in ordered(said))
        if drop:
            self.log("switch_dropped", reason="no answer")
            return
        def taken() -> None:  # (the answer is no request: the next one does not start with it)
            with self.lock:
                self.used.update(f["key"] for f in said)
                self.cut_ms = max([self.cut_ms] + [f["end"] for f in said])
        if p.get("choices"):
            found = switch.match(words, p["choices"])
            if found:
                taken()
                with self.lock:
                    self.pending_switch = None
                self.log("switch_answer", chose=found[0][1]["sid"], words=words, by="transcript")
                return self._switch_go(found[0][1], p["mode"], p["did"])
        yn = switch.yes_no(words)
        if yn is None:  # (something else: the question is dropped; the voice takes their words as ever)
            with self.lock:
                self.pending_switch = None
            self.log("switch_dropped", reason="other words", words=words)
            return
        taken()
        self._switch_answer(None, None, yn, words)

    def too_much(self) -> str:
        """Why a switch now is a transfer instead (appends pile up and the old rules are only overruled), or "". Not
        by how many switches: a handover is ~160 tokens (a real call); what is appended decides."""
        if self.instr_tokens > switch.INSTR_MAX:
            return "the instructions appended in this call are long"
        if (self.usage.get("context_ratio") or 0) >= switch.RATIO_MAX:
            return "this call's context is filling up"
        return ""

    def switch_to(self, sid: str, mode: str = switch.HOT, did: str | None = None) -> dict:
        """POST /api/live/switch: no question asked."""
        cands = {c["sid"]: c for c in switch.candidates(self.desk)}
        c = cands.get(sid)
        if c is None:
            raise KeyError(sid)
        return self._switch_go(c, mode, did)

    def _switch_go(self, cand: dict, mode: str, did: str | None) -> dict:
        why = ""
        if mode == switch.HOT:
            why = self.too_much()
            if why:
                mode = switch.COLD
        if mode == switch.COLD and self.transport == "watch":  # (the watch's audio relay is tied to one call)
            mode, why = switch.HOT, ""
        try:
            t = Target(self.desk, cand["sid"])
            info = t.info()
        except (KeyError, RuntimeError, OSError) as e:
            self.log("switch_failed", sid=cand["sid"], error=f"{type(e).__name__}: {e}"[:300])
            self._switch_say(did, f"Orbit could not reach the session {switch.describe(cand)}. Tell the user in a few words.")
            return {"switched": False, "error": str(e)}
        if mode == switch.COLD:
            return self._transfer(cand, t, info, did, why)
        return self._hot_switch(cand, t, info, did)

    def _hot_switch(self, cand: dict, t: "Target", info: dict, did: str | None) -> dict:
        """The call goes on with another session: the old part's note card, the new session's cards and voice, and
        appended: a handover, its own instructions (replacing the earlier), its state and recent work (silent)."""
        from orbit.services.live import agentvoice
        v = t.voice()
        old_name = self._bound_name()
        with self.lock:
            old_t, old_seq = self.target, self.seg_seq
            carry = switch.carry_turns(turns(self.frags), switch.CARRY_CHARS)
            self.names[old_t.sid] = old_name
            self.sid, self.target, self.name = cand["sid"], t, info.get("name") or cand["name"]
            self.names[self.sid] = self.name
            self.cache, self.seeded = {}, False
            self.snap_big = self.snap_step = None
            self.snap_due, self.snap_at = time.time() + COALESCE_S, 0.0
            self.mirrored = (0, -1, False)
            self.switches += 1
            self.switch_done_at = time.time()
            self.carry, self.carry_from = carry, old_name
            self.seg_seq = self.seq
            new_seq = self.seq
            self.vn = getattr(self, "vn", 0) + 1
            n = self.vn
        self.cfg["_voice_remind"] = v.get("remind") or ""
        self.cfg["live_ack"] = bool(v["ack"]) if v.get("ack") is not None else config.current(self.desk.settings)["live_ack"]
        threading.Thread(target=self._segment_done, args=(old_t, old_seq, new_seq, self.name), daemon=True).start()
        hand = [{"type": "session.instructions.append", "event_id": f"swh_{n}_{k}", "delegation_id": None, "content": x}
                for k, x in enumerate(agentvoice.chunks(switch.handover(old_name, info, cand.get("machine") or "")))]
        own = agentvoice.instruct_events(n, v.get("instructions") or "")
        ctx_text = " ".join(x["content"][0]["text"] for x in startup_input(self.desk, t, history=self.cfg["live_context"]))
        ctx_text, _ = cut_tokens(ctx_text, 1500)
        ctx = [{"type": "session.thinking.append", "event_id": f"swc_{n}_{k}", "delegation_id": None,
                "content": (f'Your new backend, the session "{self.name}": its state and recent work (silent context, '
                            f'do not read it out): ' if k == 0 else "(continued) ") + x}
               for k, x in enumerate(agentvoice.chunks(ctx_text, APPEND_TOKENS - 40))]
        for ev in hand + own + ctx:
            self._send(ev)
        with self.lock:
            self.instr_tokens += sum(est_tokens(e["content"]) for e in hand + own)
        self._switch_say(did, f"Done: your backend is now the session {switch.describe(cand)}. Tell the user in a few "
                              "words, then carry on with what you were talking about.")
        self.log("switched", mode="hot", sid=self.sid, name=self.name, from_sid=old_t.sid, switches=self.switches,
                 instr_tokens=self.instr_tokens, appends=len(hand + own + ctx),
                 tokens=sum(est_tokens(e["content"]) for e in hand + own + ctx))
        self._tell("state", state=self.state(transcript=False))
        return {"switched": True, "mode": "hot", "sid": self.sid, "name": self.name}

    def _bound_name(self) -> str:
        if self.name:
            return self.name
        try:
            return self.target.info().get("name") or ""
        except (KeyError, RuntimeError, OSError):
            return ""

    def _segment_done(self, old_t: "Target", from_seq: int, upto_seq: int, to_name: str) -> None:
        """The old session's part of the call: its note card; its mirror told it ended (another machine's)."""
        try:
            self._note(old_t, from_seq, upto_seq, switched_to=to_name)
        except Exception as e:  # noqa: BLE001 - the call goes on
            self.log("note_failed", error=f"{type(e).__name__}: {e}"[:300])
        if old_t.remote is not None:
            with self.lock:
                ts = transcript_turns([f for f in self.frags if f["seq"] <= upto_seq], True, False)
            try:
                old_t._call("POST", "/voice", {"op": "mirror", "call": self.id, "started": self.t0, "from": 0,
                                                "turns": ts, "ended": True})
            except Exception as e:  # noqa: BLE001 - its mirror just goes stale
                self.log("mirror_failed", error=f"{type(e).__name__}: {e}"[:200])

    def _transfer(self, cand: dict, t: "Target", info: dict, did: str | None, why: str = "") -> dict:
        """A new call with the other session: the voice says so; the call ends with `transfer` in its last state, and
        the page that held it starts the next at once (Live.carries: the latest turns go with it)."""
        name = info.get("name") or cand["name"]
        say = (f"Tell the user in a few words that you are transferring them to the session {switch.describe(cand)} "
               "now: a new call starts by itself in a moment.")
        if why:
            say = f"Orbit makes this switch a new call ({why}). " + say
        self._switch_say(did, say)
        old_name = self._bound_name()
        with self.lock:
            text = switch.carry_turns(turns(self.frags), switch.CARRY_TOKENS * 3)
        token = self.live.carry_put({"from": self.sid, "from_name": old_name, "to": cand["sid"], "text": text})
        with self.lock:
            self.transfer = {"sid": cand["sid"], "name": name, "carry": token}
        self.log("switched", mode="cold", sid=cand["sid"], name=name, from_sid=self.sid, why=why, carry_chars=len(text))
        self._later(0, self._transfer_after_bye)
        return {"switched": True, "mode": "cold", "sid": cand["sid"], "name": name, "carry": token}

    def _transfer_after_bye(self) -> None:
        start = time.time()
        while not self.ended and time.time() - start < HANG_UP_WAIT_S:
            if time.time() - start > 1.5 and time.time() - self.last_voice > 1.0:
                break
            time.sleep(0.2)
        if not self.ended:
            self.reason = "transfer"
            self.hang_up()

    # ------------------------------------------------------------------ hang-up
    def hang_up(self) -> dict:
        """session.close; wait for session.closed (a few seconds); then the sideband closes and the transcript goes
        into the bound session as a note card."""
        with self.lock:
            if self.closing or self.ended:
                return self.state(transcript=False)
            self.closing = True
        self.log("close")
        self._send({"type": "session.close", "event_id": f"close_{self.id}"})
        got = self.closed_ev.wait(CLOSE_WAIT_S)
        self.log("close_done", confirmed=got, reason=self.reason, usage=self.usage)
        self._finish(self.reason or "close_requested", confirmed=got)
        return self.state(transcript=False)

    def _finish(self, reason: str, error: str = "", confirmed: bool | None = None) -> None:
        with self.lock:
            if self.ended:
                return
            self.ended, self.closing = True, True
            self.reason = self.reason or reason
            self.error = self.error or error
        self.stop_ev.set()
        self.live.remember_last(self.sid, self.name)  # (the phone's side button calls it next: its last call's session; its name for the log)
        threading.Thread(target=self._mirror, args=(True,), daemon=True).start()
        ws = self.ws
        if ws is not None:
            ws.close()
        if self.q is not None:
            self.desk.unsubscribe(self.q)
        try:
            self.note = self._note()
        except Exception as e:  # noqa: BLE001 - the call still ends
            self.log("note_failed", error=f"{type(e).__name__}: {e}"[:300])
        self.log("ended", reason=self.reason, error=self.error, confirmed=confirmed, usage=self.usage,
                 replayed=self.dups, attaches=self.attached, note=(self.note or {}).get("id"))
        with self.lock:
            self.phase = "ended"
        self._tell("state", state={**self.state(transcript=False), "note": (self.note or {}).get("id")})
        if self.transport == "watch":
            self.log("audio", up_bytes=self.up_bytes, down_bytes=self.down_bytes, quiet_chunks=self.quiet_chunks)
        self._to_sinks(None)  # (the watch's down stream ends)

    def _note(self, target: "Target | None" = None, from_seq: int | None = None, upto_seq: int | None = None,
              switched_to: str = "") -> dict | None:
        """The call as a note card (no model call): its transcript by turn, the requests it made. After a switch, one
        per bound session: its part of the call (fragments after from_seq, up to upto_seq), its requests, in it."""
        with self.lock:
            target = target or self.target
            lo = self.seg_seq if from_seq is None else from_seq
            hi = upto_seq if upto_seq is not None else float("inf")
            sid = target.sid
            ts = turns([f for f in self.frags if lo < f["seq"] <= hi])
            reqs = [(k, self.dels[k]) for k in self.order
                    if self.dels[k].get("cid") is not None and self.dels[k].get("sid", sid) == sid]
        if not ts and not reqs:
            return None
        mins = max(1, round((time.time() - self.t0) / 60))
        when = datetime.fromtimestamp(self.t0).strftime("%H:%M")
        sent: dict[int, list[int]] = {}  # a turn of the user's → the requests it became (the delegation's offset falls in it)
        for _, d in reqs:
            k = max((i for i, (w, st, _x) in enumerate(ts) if w == "user" and st <= d["offset"]), default=None)
            if k is not None and d["cid"] not in sent.setdefault(k, []):
                sent[k].append(d["cid"])
        lines = []
        for i, (who, start, text) in enumerate(ts):
            to = (" · → " + ", ".join(f"#{c}" for c in sent[i])) if sent.get(i) else ""
            lines.append(f"**{'You' if who == 'user' else 'Voice'}** · {start // 60000}:{start // 1000 % 60:02d}{to}  \n{text}")
        made = sorted({d['cid'] for _, d in reqs})
        tail = ("Requests from this call: " + " · ".join(f"#{c}" for c in made)) if made else "No requests from this call."
        why = {"close_requested": "", "expired": " It ended: the voice session's time ran out.",
               "remote_hangup": " It ended: the page's connection closed.", "connection_lost": " It ended: the connection was lost.",
               "idle": " It ended by itself: nothing was said for a while (Settings → Voice → Hang up after).",
               "content": " It ended: a safety filter stopped it."}.get(self.reason, f" It ended ({self.reason})." if self.reason else "")
        if switched_to:
            why = f' The call went on with the session "{switched_to}".'
        elif self.switches and self.reason != "transfer":
            why = " (This session was switched to during the call.)" + why
        if self.reason == "transfer" and self.transfer:
            why = f' It ended to go on in a new call with the session "{self.transfer.get("name", "")}".'
        body = "\n\n".join(lines) + f"\n\n{tail}{why}"
        return target.note(f"Voice call · {when} · {mins} min" + (f" · → {switched_to}" if switched_to else ""), body,
                                {"label": "Voice", "data": {"live": self.live_id, "call": self.id}})


class Live:
    """The server's voice calls: one at a time."""

    def __init__(self, desk):
        self.desk = desk
        self.call: Call | None = None
        self.lock = threading.Lock()
        # What the user said for each request of a call (its words, from the transcript GPT Live sent here): the
        # proof that words an agent relays are the user's own (orbit/desk/relay.py). Memory only; the latest 300.
        self.heard: collections.deque = collections.deque(maxlen=300)
        # The transcripts of calls another machine holds with this server's sessions (that machine mirrors them here,
        # Call._mirror): sid → {call, started, turns, ended}. Memory only; the latest call of each session.
        self.mirrors: dict = {}
        self.pending: dict = {}  # voice ops sent out to the machine holding the call: id → (event, its answer)
        self.carries: dict = {}  # a transfer's carry, until the next call takes it: token → {from, from_name, to, text, at}

    def carry_put(self, c: dict) -> str:
        token = uuid.uuid4().hex[:16]
        with self.lock:
            now = time.time()
            for k in [k for k, v in self.carries.items() if now - v["at"] > switch.CARRY_TTL_S]:
                self.carries.pop(k)
            self.carries[token] = {**c, "at": now}
        return token

    def carry_take(self, token: str, sid: str) -> dict | None:
        with self.lock:
            c = self.carries.pop(token, None) if token else None
        if c is None or c.get("to") != sid or time.time() - c["at"] > switch.CARRY_TTL_S:
            return None
        return c

    def switch(self, sid: str, mode: str = switch.HOT) -> dict:
        c = self.call
        if c is None or c.ended:
            raise KeyError("call")
        if mode not in (switch.HOT, switch.COLD):
            raise ValueError("mode: hot or cold")
        return c.switch_to(sid, mode)

    def mirror(self, sid: str, b: dict) -> dict:
        with self.lock:
            m = self.mirrors.get(sid)
            if m is None or m["call"] != b.get("call"):
                m = self.mirrors[sid] = {"call": str(b.get("call") or ""), "started": b.get("started"), "turns": [],
                                         "ended": False}
            k = max(0, min(int(b.get("from") or 0), len(m["turns"])))
            m["turns"] = m["turns"][:k] + [t for t in (b.get("turns") or []) if isinstance(t, dict)]
            m["ended"] = bool(b.get("ended"))
            m["at"] = time.time()
            if len(self.mirrors) > 50:
                self.mirrors.pop(next(iter(self.mirrors)))
        return {"ok": True, "turns": len(m["turns"])}

    def transcript_for(self, sid: str, since: int = 0) -> dict:
        """The transcript of the latest call with this session: this server's call, else the mirror of another
        machine's."""
        c = self.call
        if c is not None and c.sid == sid:
            return c.transcript(since)
        with self.lock:
            m = self.mirrors.get(sid)
            if m is None:
                return {"call": None, "ended": True, "turns": []}
            return {**m, "turns": [t for t in m["turns"] if t.get("start", 0) >= since]}

    def hear(self, sid: str, words: str, call: str, delegation: str) -> None:
        if words.strip():
            self.heard.append({"sid": sid, "words": words, "call": call, "delegation": delegation, "at": time.time()})

    def model(self) -> str:
        c = config.current(self.desk.settings)
        return c["live_gemini_model"] if c["live_provider"] == "gemini" else c["live_model"]

    def start(self, sid: str, sdp: str, carry: str = "", announce: bool = False) -> dict:
        if not isinstance(sdp, str) or not sdp.strip():
            raise ValueError("an SDP offer is needed")
        Target(self.desk, sid)  # (KeyError: no such session, here or on a machine this server reaches)
        if self.provider() == "gemini" and not sdp.lstrip().startswith("v="):  # (Gemini Live: the page relays the audio; an
            return self.start_relay(sid, carry, announce)  # app's own WebRTC offer, the side button's, stays GPT Live's)
        if not keys.get(self.desk.state_dir, "openai"):
            raise NoKey("No OpenAI API key: set one in Settings → Voice")
        with self.lock:  # one call at a time, whoever asks: a second is refused, not put in the first's place
            if self.call is not None and not self.call.ended:
                raise Busy(self.call)
            new = self.call = Call(self, sid, self.model())
        new.carry_in = self.carry_take(carry, sid) if carry else None  # (a transfer: the last call's latest turns)
        new.announce = announce  # (started from the phone's side button or Siri: it says first which session it is)
        return new.create(sdp)

    def provider(self) -> str:
        return config.current(self.desk.settings)["live_provider"]

    def start_relay(self, sid: str, carry: str = "", announce: bool = False) -> dict:
        """A page's call with Gemini Live: as the watch's (the audio through this server, RelayPC posts and plays it);
        {call, relay: true, sdp: ""}."""
        Target(self.desk, sid)
        with self.lock:
            if self.call is not None and not self.call.ended:
                raise Busy(self.call)
            new = self.call = Call(self, sid, self.model(), transport="watch")
        new.carry_in = self.carry_take(carry, sid) if carry else None
        new.announce = announce
        return {**new.create_ws(), "relay": True, "sdp": ""}

    def start_watch(self, sid: str) -> dict:
        """A call whose audio comes and goes through this server (the watch, §12)."""
        Target(self.desk, sid)
        gemini = self.provider() == "gemini"
        if not keys.get(self.desk.state_dir, "gemini" if gemini else "openai"):
            raise NoKey(f"No {'Gemini' if gemini else 'OpenAI'} API key: set one in Settings → Voice")
        with self.lock:
            if self.call is not None and not self.call.ended:
                raise Busy(self.call)
            new = self.call = Call(self, sid, self.model(), transport="watch")
        return new.create_ws()

    def watch_call(self, call: str) -> Call:
        """The watch's call by its id (KeyError: none, another, or not the watch's)."""
        c = self.call
        if c is None or c.id != call or c.transport != "watch":
            raise KeyError(call)
        return c

    def stop(self, call: str = "") -> dict:
        c = self.call
        if c is None or (call and c.id != call):
            raise KeyError(call or "call")
        return c.hang_up()

    def video(self, call: str, on: bool, kind: str = "camera") -> dict:
        c = self.call
        if c is None or c.ended or (call and c.id != call):
            raise KeyError(call or "call")
        return c.video(on, "screen" if kind == "screen" else "camera")

    def voice_op_for(self, sid: str, op: str, b: dict) -> dict:
        """A voice op of a session's agent: into this server's call with that session, else out as an event for the
        server holding a call with it (its federation takes it, as hang_up_for), which says it took it (op_applied);
        no answer within OP_WAIT_S: no call with this session runs anywhere."""
        c = self.call
        if c is not None and not c.ended and c.sid == sid:
            return {"applied": True, **c.voice_op(op, b)}
        oid = uuid.uuid4().hex[:12]
        ev, box = threading.Event(), {}
        with self.lock:
            self.pending[oid] = (ev, box)
        try:
            self.desk.broadcast({"t": "live-op", "sid": sid, "op": op, "b": b, "id": oid})
            if ev.wait(OP_WAIT_S):
                return {"applied": True, "by": box.get("by", ""), **(box.get("result") or {})}
        finally:
            with self.lock:
                self.pending.pop(oid, None)
        return {"applied": False, "call": None}

    def op_applied(self, oid: str, b: dict) -> dict:
        """The machine holding the call took a voice op this server sent out (voice_op_for)."""
        with self.lock:
            ev, box = self.pending.get(oid, (None, None))
        if ev is None:
            return {"ok": False}
        box.update({"by": str(b.get("by") or "")[:80], "result": b.get("result") if isinstance(b.get("result"), dict) else {}})
        ev.set()
        return {"ok": True}

    def call_elsewhere(self, sid: str) -> bool:
        """Another machine holds a running call with this session (its mirror is fresh)."""
        with self.lock:
            m = self.mirrors.get(sid)
            return bool(m and not m["ended"] and time.time() - m.get("at", 0) < 3 * MIRROR_BEAT_S)

    def hang_up_for(self, sid: str) -> dict:
        """`orbit-agent hangup` from a session's agent: this server's call with that session ends; with no call here
        (the call is held by another machine's server, this one's session its backend) the ask goes out as an event,
        which that server's federation takes."""
        c = self.call
        if c is not None and not c.ended and (not sid or c.sid == sid):
            c.hang_up()
            return {"ended": True, "call": c.id}
        self.desk.broadcast({"t": "live-hangup", "sid": sid})
        return {"ended": False, "asked": True}

    def state(self) -> dict:
        c = self.call
        return {**({"call": None} if c is None else c.state()), "last": self.last(), "provider": self.provider()}  # (the app's side button: relay or not)

    def remember_last(self, sid: str, name: str) -> None:
        """The session the last call ended with (after any switch), kept over restarts: the phone's side button and
        Siri call it next (ios/Orbit/NativeCall.swift pickSession)."""
        try:
            p = self.desk.state_dir / "live" / "last-call.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"sid": sid, "name": name, "time": time.time()}))
        except OSError:
            pass

    def last(self) -> dict:
        try:
            return json.loads((self.desk.state_dir / "live" / "last-call.json").read_text())
        except (OSError, ValueError):
            return {}

    def shutdown(self) -> None:
        c = self.call
        if c is not None and not c.ended:
            c.hang_up()
