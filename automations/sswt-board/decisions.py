"""Parse the Zen `❖ Decisions` block from a session's last message.

Two sources, one parser:
- transcript markdown (local):  "Question?\\n  **`D`** Yes: … (recommended)\\n  **`E`** Drop it"
- the rendered terminal screen (remote `terminals read`): bold and backticks gone, long
  lines wrapped onto indented continuation lines, followed by the status line and TUI chrome.

Structure comes from indentation: an option is a capital letter plus text indented deeper
than its question; a line deeper than the option continues it; a line before any option
continues the question. Only the last block counts, and a user prompt line after it (the
session moved on) discards it.
"""
import hashlib
import json
import re

BANNER = "❖ Decisions"
STATUS_FIRST = set("🙏🤷⚠🟡🟢⬜🏁⛏" "🛑⏳💡✅💬")  # sign-offs, then retired ones
OPTION = re.compile(r"^(\s*)([A-Z])\s+(\S.*)$")
USER_PROMPT = re.compile(r"^\s*[>❯]\s+\S")
RECOMMENDED = re.compile(r"\s*\(recommended\)\s*")
TITLE_LINE = re.compile(r"^\s*(?:\*\*)?(Notes|Verdict|Next)(?:\*\*)?\s*$")
MAX_TAIL = 1500


def _clean(line):
    return line.replace("**", "").replace("`", "").rstrip()


def _is_end(s):
    if s[0] in STATUS_FIRST or s.startswith("✻"):
        return True
    return len(s) >= 8 and set(s) <= set("─━-—")


def block_hash(questions):
    norm = [[q["text"], [[o["letter"], o["text"]] for o in q["opts"]]] for q in questions]
    return hashlib.sha1(json.dumps(norm, ensure_ascii=False).encode()).hexdigest()[:12]


def parse(text):
    """{'questions': [{text, opts: [{letter, text, recommended}]}], 'hash'} or None."""
    if not text or BANNER not in text:
        return None
    lines = text.splitlines()
    start = max(i for i, ln in enumerate(lines) if BANNER in ln)
    rest = lines[start + 1:]
    if any(USER_PROMPT.match(ln) for ln in rest):
        return None
    questions, q, opt, gap = [], None, None, False
    for raw in rest:
        line = _clean(raw)
        s = line.strip()
        if not s:
            gap, opt = True, None
            continue
        if _is_end(s):
            break
        ind = len(line) - len(line.lstrip())
        m = OPTION.match(line)
        if m and q is not None and ind > q["ind"]:
            opt = {"letter": m.group(2), "text": m.group(3).strip(), "ind": ind}
            q["opts"].append(opt)
        elif opt is not None and ind > opt["ind"]:
            opt["text"] += " " + s
        elif q is not None and not q["opts"] and not gap:
            q["text"] += " " + s
        else:
            q, opt = {"text": s, "opts": [], "ind": ind}, None
            questions.append(q)
        gap = False
    out = []
    for q in questions:
        if not q["opts"]:
            continue
        opts = []
        for o in q["opts"]:
            rec = bool(RECOMMENDED.search(o["text"]))
            opts.append({"letter": o["letter"], "text": RECOMMENDED.sub(" ", o["text"]).strip(),
                         "recommended": rec})
        out.append({"text": q["text"], "opts": opts})
    if not out:
        return None
    return {"questions": out, "hash": block_hash(out)}


def _body(lines, start):
    """The cleaned, de-indented text under the title line at `start`, up to the next title,
    Decisions banner or end-of-reply line."""
    body = []
    for raw in lines[start + 1:]:
        line = _clean(raw)
        s = line.strip()
        if s and (_is_end(s) or TITLE_LINE.match(line) or BANNER in line):
            break
        body.append(line)
    inds = [len(ln) - len(ln.lstrip()) for ln in body if ln.strip()]
    cut = min(inds) if inds else 0
    return "\n".join(ln[cut:] for ln in body).strip()[:MAX_TAIL]


def tail_section(text):
    """The last Notes / Verdict / Next section of a reply that ends without a Decisions block:
    {'kind': 'notes'|'verdict'|'next', 'title', 'text', 'hash'}, or None. A Decisions banner after
    the section means the block owns the reply; a user prompt after it means the session moved on."""
    if not text:
        return None
    lines = text.splitlines()
    banner = max((i for i, ln in enumerate(lines) if BANNER in ln), default=-1)
    start = max((i for i, ln in enumerate(lines) if TITLE_LINE.match(ln)), default=-1)
    if start < 0 or start < banner or any(USER_PROMPT.match(ln) for ln in lines[start + 1:]):
        return None
    body_text = _body(lines, start)
    if not body_text:
        return None
    title = TITLE_LINE.match(lines[start]).group(1)
    digest = hashlib.sha1(f"{title}\n{body_text}".encode()).hexdigest()[:12]
    return {"kind": title.lower(), "title": title, "text": body_text, "hash": digest}


def reply_sections(text, screen=False):
    """Every Notes / Verdict / Next section of the session's latest reply, in that order:
    [{'kind', 'title', 'text'}] (the Decisions block comes from parse). A screen read still shows
    older replies above the newest, so only the text after its last user prompt counts."""
    if not text:
        return []
    lines = text.splitlines()
    if screen:
        lines = lines[1 + max((i for i, ln in enumerate(lines) if USER_PROMPT.match(ln)), default=-1):]
    last = {}
    for i, ln in enumerate(lines):
        m = TITLE_LINE.match(ln)
        if m:
            last[m.group(1)] = i
    out = []
    for title in ("Notes", "Verdict", "Next"):
        body = _body(lines, last[title]) if title in last else ""
        if body:
            out.append({"kind": title.lower(), "title": title, "text": body})
    return out


def letters(parsed):
    return {o["letter"] for q in (parsed or {}).get("questions", []) for o in q["opts"]}


def reply_text(picks, parsed):
    """Validate picked letters against the parsed block; return 'D G' in block order."""
    valid = letters(parsed)
    picks = [p.strip().upper() for p in picks if p and p.strip()]
    if not picks or any(len(p) != 1 or p not in valid for p in picks):
        return None
    order = [o["letter"] for q in parsed["questions"] for o in q["opts"]]
    seen = []
    for letter in order:
        if letter in picks and letter not in seen:
            seen.append(letter)
    return " ".join(seen)
