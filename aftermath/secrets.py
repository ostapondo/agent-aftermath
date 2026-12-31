"""Recognise secrets, so that they are never stored or printed.

All repetitions that can overlap are bounded, because a file may hold one very long line.
"""

import re
from fnmatch import fnmatch
from pathlib import Path

SECRET_FOLDERS = ("*credential*", "*secret*", "*token*", ".bundle", ".docker", ".kube")
SECRET_FILES = (
    ".env*",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "env",
    "hosts.yml",  # GitHub CLI login
    "id_*",  # SSH keys
    "rclone.conf",
    # Package managers keep logins to private registries here, in many forms.
    ".bunfig.toml",
    ".condarc",
    ".gemrc",
    ".yarnrc*",
    "gradle.properties",
    "nuget.config",
    "pip.conf",
    "*.key",
    "*.p12",
    "*.pem",
    "*passw*",
    *SECRET_FOLDERS,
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
    # https://<user:password>@host, but not https://host:8080/@scope
    r"(?<=://)[^/\s:@]{0,200}:(?!/|\d{1,5}[/?#])(?:[^/\s]*|[^\s\"']{0,100})(?=@)",
)

SECRET_NAME = (
    r"(?:(?:api|access|private)[_-]?key|secret|token|password|passwd|passphrase)[\w-]{0,64}"
)


def _option_of(program: str, option: str) -> str:
    """Match a command up to an option with a secret. Going word by word keeps this fast."""
    return rf"\b{program}(?:[ \t]+(?!{option})[^\s|;&]+){{0,20}}+[ \t]+{option}"


# What comes right before a secret.
SECRET_PREFIXES = (
    SECRET_NAME + r"\\?[\"']?(?:\s*[=:]\s*|\s+)",  # API_KEY=, "token":, --password
    r"--[\w-]{0,64}" + SECRET_NAME + r"[\"']\s*,\s*",  # "--api-key", in a list of arguments
    SECRET_NAME + r"</(?:key|string)>\s{0,200}<string>",  # LaunchAgents
    r"<[\w.:-]{0,64}" + SECRET_NAME + ">",  # <password>
    r"(?-i:[A-Z0-9]_KEY)[\"']?\s*[=:]\s*",  # OPENAI_KEY=, but not sort_key=
    r"(?:pass|pwd)[\"']?\s*[=:]\s*",  # DB_PASS=, MYSQL_PWD=, pass =
    r"authorization[\"']?\s*[=:]\s*[\"']?(?:\w+\s+)?",  # Authorization: Basic
    r"\bbearer\s+(?=[^\s\d]{0,200}\d)",  # A token has digits, unlike the word after "bearer".
    r"\b_auth[\"']?(?:\s*[=:]\s*|\s+)",  # npm config set _auth
    _option_of("curl", r"(?:-b\s*|--cookie[\s=])(?=[^\s=]{1,200}=)"),
    _option_of("https?", r"(?:-a\s*|--auth[\s=])(?=[^\s:]{1,200}:)"),  # HTTPie
    # curl -u user:password, but not docker run -u 1000:1000
    r"\s(?:-[a-z]{0,5}u\s{0,8}|--(?:proxy-)?user[\s=])(?=[^\s:=]{1,200}:)(?!\d+:\d+(?:\s|$))",
    _option_of(r"(?:mysql|mariadb)\w*+", r"-p(?=\S)"),  # mysql -ppassword
    r"\bsshpass\s+-p\s*",
    _option_of("login", r"-p\s*"),  # docker login -p password
    _option_of("redis-cli", r"-a\s+"),
)
QUOTED = r"\\\"[^\"]*\"|\"(?:\\.|[^\"\\])*\"|'[^']*'"
# The shell joins quoted pieces: 'it'"'"'s' is one value.
# In a value that starts without quotes, a quote may also close the text around it: 'TOKEN=x' 'y'.
JOINED = r"(?![\"'][\s,;)\]}])" + f"(?:{QUOTED})"
VALUE = (
    rf"(?:{QUOTED})(?:{QUOTED}|[^\s\"',}}])*"
    rf"|[^\s\"'](?:\\ |[^\s\"']|{JOINED})*"
    r"|[\"'][^\s\"']+"  # The closing quote is missing.
)

_secret_value = re.compile("|".join(SECRET_VALUES))
_after_prefix = re.compile(f"({'|'.join(SECRET_PREFIXES)})(?:{VALUE})", re.IGNORECASE)
# '--password=two words' or '-ptwo words'
_cookies = re.compile(r"(\bcookie:\s*)[^\"'\n]+", re.IGNORECASE)
_piped = re.compile(
    r"(\b(?:echo|printf)\s)[^\n|]{1,200}+(?=\|[^\n|]{0,200}--(?:password-stdin|with-token))"
)
_quoted_option = re.compile(rf"('--?[\w-]{{0,64}}{SECRET_NAME}=|'-p)[^']*", re.IGNORECASE)


def is_secret_file(path: Path, content: bytes) -> bool:
    # A link may have a harmless name.
    if any(_matches(name, SECRET_FILES) for name in (path.name, path.resolve().name)):
        return True
    home = Path.home()
    folders = path.parent.relative_to(home).parts if path.is_relative_to(home) else ()
    if any(_matches(folder, SECRET_FOLDERS) for folder in folders):
        return True
    # Without the zero bytes, UTF-16 can be searched too.
    text = content.replace(b"\0", b"").decode("utf-8", errors="replace")
    return bool(_secret_value.search(text) or _after_prefix.search(text))


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(name.lower(), pattern) for pattern in patterns)


def redact(text: str) -> str:
    """Replace secret values with `***` and keep the rest of the text."""
    text = _secret_value.sub("***", text)
    text = _cookies.sub(r"\1***", text)
    text = _piped.sub(r"\1*** ", text)
    text = _quoted_option.sub(r"\1***", text)
    return _after_prefix.sub(r"\1***", text)
