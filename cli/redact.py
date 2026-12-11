"""Secret redaction for subagent-doctor output. Stdlib only."""
import re

# (name, pattern). Patterns with a group named "v" redact only that group.
PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}")),
    ("openai-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("stripe-key", re.compile(r"\b[rsp]k_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer", re.compile(r"(?i)\bbearer\s+(?P<v>[A-Za-z0-9._~+/=-]{16,})")),
    ("url-credentials", re.compile(r"://[^/\s:@]+:(?P<v>(?!\[REDACTED\])[^/\s@]+)@")),
    # KEY=value / key: value where the key name looks secret (.env lines, configs, CLI flags).
    # Not: shell substitutions, <placeholders>, values already masked, or code calls like f(x).
    ("secret-assignment", re.compile(
        r"(?i)\b[A-Z0-9_.-]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|private[_-]?key|access[_-]?key)[A-Z0-9_]*"
        r"""["']?\s*[:=]\s*["']?(?P<v>(?!\$\(|\$\{|<|\*\*\*|\[REDACTED\]|[\w.]*\()[^\s"',;]{6,})""")),
]

MASK = "[REDACTED]"


def find_secrets(text):
    """Return the names of the secret patterns found in text."""
    if not text:
        return []
    return [name for name, pat in PATTERNS if pat.search(text)]


def redact(text):
    """Replace every secret in text with [REDACTED]."""
    if not text:
        return text

    def sub(m):
        if "v" in m.re.groupindex and m.group("v"):
            s, e = m.span("v")
            return m.group(0)[: s - m.start()] + MASK + m.group(0)[e - m.start():]
        return MASK

    for _, pat in PATTERNS:
        text = pat.sub(sub, text)
    return text

