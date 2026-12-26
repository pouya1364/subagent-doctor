"""Strict parser for the YAML frontmatter of agent files. Stdlib only.

Covers the YAML subset agent files use: `key: value` scalars, quoted strings,
block and flow lists, block scalars (| >) and nested maps (kept as raw text).
Errors are what stops Claude Code loading the file, as seen with version 2.1.348.
Problems that strict YAML rejects but Claude Code recovers from (an unquoted
': ' in a description, a repeated key, most tabs) are warnings. It is deliberately not a full YAML implementation.
"""
import re
import textwrap

KEY = re.compile(r"^([\"']?)([A-Za-z_][\w-]*)\1\s*:(?:[ \t]+(.*?))?\s*$")
BLOCK = re.compile(r"^[|>][+-]?\d?$")
NOT_TEXT = re.compile(r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?|0x[0-9a-fA-F]+|0o[0-7]+|true|True|TRUE|false|False|FALSE|null|Null|NULL|~")


def parse(text):
    """-> {"fm": dict or None, "body": str, "body_start": int, "multiline": set, "issues": [...]}

    issues: {"sev": "error"|"warn", "rule": str, "line": int, "msg": str}
    """
    issues, multiline = [], set()

    def add(sev, rule, line, msg):
        issues.append({"sev": sev, "rule": rule, "line": line, "msg": msg})

    if text.startswith("\ufeff"):
        add("warn", "bom", 1, "file starts with a byte-order mark, so the first line is not exactly ---")
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = {"fm": None, "body": text, "body_start": 1, "multiline": multiline, "issues": issues}

    if not lines or lines[0].rstrip() != "---":
        first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
        if first is not None and lines[first].rstrip() == "---":
            add("error", "blank-above", first + 1, "%d blank line(s) above the opening ---" % first)
        elif not issues:
            add("error", "no-frontmatter", 1, "file does not start with a --- frontmatter block")
        return out
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if end is None:
        add("error", "unclosed", 1, "opening --- has no closing ---")
        return out

    fm, block, i = {}, lines[1:end], 0
    if next((ln for ln in block if ln.strip()), "").startswith(" "):  # every line indented alike is fine
        block = textwrap.dedent("\n".join(block)).split("\n")
    while i < len(block):
        ln, no = block[i], i + 2
        if not ln.strip() or ln.lstrip().startswith("#"):
            i += 1
            continue
        indent = ln[: len(ln) - len(ln.lstrip())]
        if "\t" in indent:
            add("error", "yaml-tab", no, "tab used for indentation; YAML allows spaces only")
            i += 1
            continue
        if indent:
            add("error", "yaml-indent", no, "unexpected indented line")
            i += 1
            continue
        m = KEY.match(ln)
        if not m:
            add("error", "yaml-syntax", no, "not a 'key: value' line: %r" % ln[:60])
            i += 1
            continue
        key, raw = m.group(2), (m.group(3) or "")
        if key in fm:
            add("warn", "yaml-duplicate-key", no, "key %r appears twice; the last one is used" % key)
        # a list, or the bracket that closes one, may start in the first column
        flush = r"-(\s|$)" if not raw or raw[0] == "#" else r"[\]}]\s*$" if raw[0] in "[{" else r"$"
        j, cont = i + 1, []
        while j < len(block) and (not block[j].strip() or block[j][:1] in " \t" or re.match(flush, block[j])):
            cont.append((j + 2, block[j]))
            j += 1
        while cont and not cont[-1][1].strip():
            cont.pop()
        for cno, cl in cont:
            if "\t" in cl[: len(cl) - len(cl.lstrip())]:
                add("error" if BLOCK.match(raw) else "warn", "yaml-tab", cno, "tab used for indentation; YAML allows spaces only")
        fm[key] = _value(key, raw, cont, no, add, multiline)
        i = j
    out.update(fm=fm, body="\n".join(lines[end + 1:]), body_start=end + 2)
    return out


def _value(key, raw, cont, no, add, multiline):
    texts = [c.strip() for _, c in cont if c.strip()]
    if raw.startswith("#"):
        raw = ""
    if not raw:
        if not texts:
            return None
        if texts[0].startswith("-"):  # block list; nested lines under an item are ignored
            return [_unquote(_strip_comment(t[1:].strip())) for t in texts if t.startswith("-")]
        if key in ("name", "description"):
            add("error", "yaml-not-text", no, "%s holds nested fields, not text, so the file is skipped" % key)
        return "\n".join(c for _, c in cont)  # nested map: kept raw
    if BLOCK.match(raw):
        multiline.add(key)
        if not texts:
            return ""
        return ("\n" if raw[0] == "|" else " ").join(texts)
    if raw[0] in "\"'":
        q = raw[0]
        whole = " ".join([raw] + texts)
        close = _find_close(whole, q)
        if close is None:
            add("error", "yaml-unclosed-quote", no, "%s value opens a %s quote that never closes" % (key, q))
            return raw[1:]
        rest = _strip_comment(whole[close + 1:]).strip()
        if rest:
            add("error", "yaml-after-quote", no, "%s has text after the closing quote: %r" % (key, rest[:40]))
        if texts:
            multiline.add(key)
        return _unquote(whole[: close + 1])
    if raw[0] in "[{":
        whole = " ".join([raw] + texts)
        close = "]" if raw[0] == "[" else "}"
        if close not in whole:
            add("warn", "yaml-unclosed-flow", no, "%s opens %s without a closing %s" % (key, raw[0], close))
            return raw
        if raw[0] == "{":
            return whole
        return [_unquote(x) for x in _split(whole[1: whole.rindex("]")])]
    if raw[0] in "@`%":
        add("warn", "yaml-reserved", no, "%s starts with %r, which strict YAML rejects; quote the value" % (key, raw[0]))
    elif raw[0] == "*":
        add("warn", "yaml-reserved", no, "%s starts with *, which strict YAML reads as an alias; quote the value" % key)
    elif raw[0] in "&!":
        add("warn", "yaml-anchor-tag", no, "%s starts with %r, read as an anchor or tag; quote the value" % (key, raw[0]))
    elif raw[:2] in ("- ", "? ", ": "):
        add("warn", "yaml-reserved", no, "%s starts with %r, which strict YAML rejects; quote the value" % (key, raw[:2]))
    value = " ".join([raw] + texts)
    if texts:
        multiline.add(key)
    stripped = _strip_comment(value)
    if stripped != value:
        if key == "description":  # elsewhere a comment is normal
            add("warn", "yaml-comment", no, "%s contains ' #', so YAML drops everything after it" % key)
        value = stripped
    if key in ("name", "description") and NOT_TEXT.fullmatch(value):
        add("error", "yaml-not-text", no, "%s %s is read as a number, true/false or empty, not text, so the file is skipped" % (key, value))
    if texts and re.search(r":(\s|$)", value):
        add("error", "yaml-colon", no, "%s spans several lines and has an unquoted ': ', so the file does not parse" % key)
    elif re.search(r":(\s|$)", value):
        add("warn", "yaml-colon", no, "%s has an unquoted ': ', which strict YAML rejects (Claude Code 2.1 recovers; other tools may not)" % key)
    return value


def _find_close(s, q):
    i = 1
    while i < len(s):
        if q == '"' and s[i] == "\\":
            i += 2
            continue
        if s[i] == q:
            if q == "'" and s[i + 1: i + 2] == "'":
                i += 2
                continue
            return i
        i += 1
    return None


def _strip_comment(s):
    m = re.search(r"\s#", s)
    return s[: m.start()].rstrip() if m else s


def _unquote(s):
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return s[1:-1].replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


def as_list(v):
    """tools-style value -> list of names (comma string, YAML list, or None)."""
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return _split(str(v))


def _split(s):
    """Split at commas, but not inside brackets or quotes: 'Agent(a, b), Read' is two entries."""
    return [x.strip() for x in re.findall(r"""(?:"[^"]*"|'[^']*'|\([^)]*\)|[^,])+""", s) if x.strip()]
