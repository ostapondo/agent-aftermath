"""Recognise secrets, so that they are never stored or printed.

All repetitions that can overlap are bounded, because a file may hold one very long line.
"""

import re
from fnmatch import fnmatch
from pathlib import Path

SECRET_FILES = (
    ".env*",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "env",
    "hosts.yml",  # GitHub CLI login
    "id_*",  # SSH keys
    "rclone.conf",
    "*.key",
    "*.p12",
    "*.pem",
    "*credential*",
    "*secret*",
    "*token*",
)

# Secrets that are recognisable on their own.
SECRET_VALUES = (
    r"\b[sr]k[-_][\w-]{16,}",  # OpenAI, Anthropic, Stripe
    r"\bgh[a-z]_\w{20,}",  # GitHub
    r"\bgithub_pat_\w{20,}",  # GitHub, fine-grained
    r"\bglpat-[\w-]{20,}",  # GitLab
    r"\bnpm_\w{20,}",  # npm
    r"\bxox[a-z]-[\w-]{10,}",  # Slack
    r"\bAKIA[A-Z0-9]{16}\b",  # AWS
    r"\bAIza[\w-]{30,}",  # Google
    r"\beyJ[\w-]{10,}\.[\w-]+\.[\w-]*",  # JSON Web Token
    r"\bAGE-SECRET-KEY-\w+",  # age
    r"\bhf_[A-Za-z0-9]{20,}",  # Hugging Face
    r"\bpypi-[A-Za-z0-9_-]{20,}",  # PyPI
    r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",  # SendGrid
    r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY",
    r"(?<=://)[^/\s:@]{0,200}:[^/\s@]+(?=@)",  # https://<user:password>@host
)

SECRET_NAME = (
    r"(?:api_?key|access_?key|private_?key|secret|token|password|passwd|passphrase)[\w-]{0,64}"
)

# What comes right before a secret.
SECRET_PREFIXES = (
    SECRET_NAME + r"\\?[\"']?(?:\s*[=:]\s*|\s+)",  # API_KEY=, "token":, --password
    r"(?:pass|pwd)[\"']?\s*[=:]\s*",  # DB_PASS=, MYSQL_PWD=, pass =
    r"authorization[\"']?\s*[=:]\s*[\"']?(?:\w+\s+)?",  # Authorization: Basic
    # curl -u user:password, but not docker run -u 1000:1000
    r"\s(?:-[a-z]{0,5}u\s{0,8}|--user[\s=])(?=[^\s:=]{1,200}:)(?!\d+:\d+(?:\s|$))",
    r"\bmysql\w*\s[^\n|;&]{0,200}?-p(?=\S)",  # mysql -ppassword
    r"\bsshpass\s+-p\s*",
    r"\blogin\s[^\n|;&]{0,200}?-p\s+",  # docker login -p password
    r"\bredis-cli\s[^\n|;&]{0,200}?-a\s+",
)
QUOTED = r"\\\"[^\"]*\"|\"(?:\\.|[^\"\\])*\"|'[^']*'"
# The shell joins quoted pieces: 'it'"'"'s' is one value.
VALUE = rf"(?:{QUOTED})(?:{QUOTED}|[^\s\"',}}])*|[^\s\"']+"

_secret_value = re.compile("|".join(SECRET_VALUES))
_after_prefix = re.compile(f"({'|'.join(SECRET_PREFIXES)})(?:{VALUE})", re.IGNORECASE)
# '--password=two words' or '-ptwo words'
_quoted_option = re.compile(rf"('--?[\w-]{{0,64}}{SECRET_NAME}=|'-p)[^']*", re.IGNORECASE)


def is_secret_file(path: Path, content: bytes) -> bool:
    if any(fnmatch(path.name.lower(), pattern) for pattern in SECRET_FILES):
        return True
    text = content.decode("utf-8", errors="replace")
    return bool(_secret_value.search(text) or _after_prefix.search(text))


def redact(text: str) -> str:
    """Replace secret values with `***` and keep the rest of the text."""
    text = _secret_value.sub("***", text)
    text = _quoted_option.sub(r"\1***", text)
    return _after_prefix.sub(r"\1***", text)
