"""Recognise secrets, so that they are never stored or printed.

All repetitions that can overlap are bounded, because a file may hold one very long line.
"""

import re
import shlex
from fnmatch import fnmatch
from pathlib import Path

SECRET_FOLDERS = ("*credential*", "*secret*", "*token*", ".bundle", ".docker", ".kube")
SECRET_FILES = (
    ".env*",
    ".netrc",
    "auth.json",  # Podman, Composer, coding agents
    "auth.toml",  # Poetry
    "sitemanager.xml",  # FileZilla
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
    r"\bA[KS]IA[A-Z0-9]{16}\b",  # AWS
    r"\bAIza[\w-]{30,}",  # Google
    r"\bya29\.[\w-]{20,}",  # Google, short-lived
    # JSON Web Token. The part before it keeps one long word from being searched many times.
    r"(?<![\w-])eyJ[\w-]{10,}\.[\w-]+\.[\w-]*",
    r"\bdop_v1_\w{20,}",  # DigitalOcean
    r"\bhvs\.[\w-]{20,}",  # HashiCorp Vault
    r"\bdapi[0-9a-f]{32}",  # Databricks
    r"\bshp[a-z]{2}_[0-9a-fA-F]{20,}",  # Shopify
    r"\b\d{8,10}:[\w-]{35}(?![\w-])",  # Telegram bot
    r"\bhooks\.slack\.com/services/[^\s\"']+",
    r"\bdiscord(?:app)?\.com/api/webhooks/[^\s\"']+",
    r"\bAGE-SECRET-KEY-\w+",  # age
    r"\bhf_[A-Za-z0-9]{20,}",  # Hugging Face
    r"\bpypi-[A-Za-z0-9_-]{20,}",  # PyPI
    r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",  # SendGrid
    r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY",
    # https://<user:password>@host, but not https://host:8080/@scope
    r"(?<=://)(?=[^/\s:@]{0,200}\d)[^/\s:@]{12,200}(?=@)",  # https://<token>@host
    r"(?<=://)[^/\s:@]{0,200}:(?!/|\d{1,5}[/?#])(?:[^/\s]*|[^\s\"']{0,100})(?=@)",
)

SECRET_NAME = (
    r"(?:(?:api|access|private)[_-]?key|secret|token(?!iz)|password|passwd|passphrase)[\w-]{0,64}"
)


def _option_of(program: str, option: str) -> str:
    """Match a command up to an option with a secret. Going word by word keeps this fast."""
    return rf"\b{program}(?:[ \t]+(?!{option})[^\s|;&]+){{0,20}}+[ \t]+{option}"


# The end of a name, and what stands between it and a value: `token =`, `"token":`, `['token'] =>`
_IS = r"\\?[\"']?\]?\s*(?:=>|:=|==?|:)\s*"

# What comes right before a secret, in commands as well as in files.
_SETTINGS = (
    SECRET_NAME + _IS,
    r"(?-i:[A-Z0-9]_(?:KEY|PAT))" + _IS,  # OPENAI_KEY=, but not sort_key=
    r"(?<!\bby)(?<!\bcom)(?:pass|pwd)" + _IS,  # DB_PASS=, MYSQL_PWD=, pass =
    r"\b(?:psk|credentials|npmAuthIdent|[\w-]{0,64}key-data)" + _IS,  # Wi-Fi, Yarn, Kubernetes
    r"\bBUNDLE_\w{1,100}?__\w{1,100}" + _IS,  # Ruby registries
)
_OPTIONS = (
    _option_of("curl", r"(?:-b\s*|--cookie[\s=])(?=[^\s=]{1,200}=)"),
    _option_of("https?", r"(?:-a\s*|--auth[\s=])(?=[^\s:]{1,200}:)"),  # HTTPie
    # curl -u user:password, but not docker run -u 1000:1000
    r"\s(?:-[a-z]{0,5}u\s{0,8}|--(?:proxy-)?user[\s=])(?=[^\s:=]{1,200}:)(?!\d+:\d+(?:\s|$))",
    _option_of(r"(?:mysql|mariadb)\w*+", r"-p(?=\S)"),  # mysql -ppassword
    _option_of(r"mongo\w*+", r"-p\s*"),
    r"\bsshpass\s+-p\s*",
    _option_of("login", r"-p\s*"),  # docker login -p password
    _option_of("twine", r"-p\s*"),
    _option_of("redis-cli", r"-a\s+"),
    _option_of("nuget", r"-k\s+"),
    _option_of("secret set", r"(?:-b\s*|--body[\s=])"),  # GitHub CLI
    r"\bcargo\s+login\s+(?!-)",
    r"\bhttp-basic\.\S{1,200}\s+\S{1,200}\s+",  # poetry config, composer config
    r"\bpypi-token\.\S{1,200}\s+",
    # bundle config set <host> user:password
    r"\bbundle\s+config\s+(?:(?:set|--\w{1,20})\s+){0,3}\S{1,200}\s+(?=[^\s:]{1,200}:[^\s/])",
)
_OTHERS = (
    r"(?<!-)--[\w-]{0,64}" + SECRET_NAME + r"[\"']\s*,\s*",  # "--api-key", in a list of arguments
    r"(?<!-)--[\w-]{0,64}" + SECRET_NAME + r"\s+",
    r"(?<!-)--(?:[\w-]{0,64}-)?(?:pass|pwd|requirepass|credentials)\s+",
    r"[?&](?:key|sig|signature)=",  # Signed links
    SECRET_NAME + r"</(?:key|string)>\s{0,200}<string>",  # LaunchAgents
    r"<[\w.:-]{0,64}" + SECRET_NAME + ">",  # <password>
    r"<pass(?:\s[^<>]{0,100})?>",  # FileZilla
    r"[\"']auth[\"']\s*:\s*(?=[\"'][\w+/=]{12})",  # Docker, Podman
    r"authorization[\"']?\s*[=:]\s*[\"']?(?:\w+\s+)?",  # Authorization: Basic
    r"\bbearer\s+(?=[^\s\d]{0,200}\d)",  # A token has digits, unlike the word after "bearer".
    r"\b_auth[\"']?(?:\s*[=:]\s*|\s+)",  # npm config set _auth
    r"(?-i:\bset\s+(?:-\w+\s+){0,3}\w{0,64}(?:KEY|PAT|TOKEN|SECRET|PASSWORD)\s+)",  # fish
)
# In a command, any word after a name may be the secret.
_BARE_NAME = SECRET_NAME + r"[\"']?\s+(?!-\w\b|--\w)"
# In a file, most of these are sentences or other settings, such as "PasswordAuthentication no".
_BARE_NAME_IN_FILE = SECRET_NAME + r"[\"']?[ \t]+(?=[^\s\d]{0,200}\d)(?!\d+(?:\s|$))"
# Unless it is clear that this is a secret: it has quotes, ends its line or follows a login.
_WHOLE_NAME = (
    r"(?:(?:api|access|private)[_-]?key|token|password|passwd|passphrase|secret)(?![A-Za-z])"
)
_CLEAR_SECRETS_IN_FILE = (
    _WHOLE_NAME + r"[\"']?[ \t]+(?:\.[ \t]+)?(?=[\"'][^\s])",
    _WHOLE_NAME + r"[\"']\s+value\s*=\s*",  # <add key="password" value="...">
    r"(?m:^)[^\w\n]{0,40}[\w-]{0,64}?" + _WHOLE_NAME + r"[ \t]+(?=\S+[ \t]*(?:#|\r|(?m:$)))",
    r"\b(?:login|user|username)[ \t]+\S{1,200}[ \t]+password[ \t]+",
)
# What a file may set without giving away a secret: a switch, a variable or a command.
_HARMLESS = (
    r"(?![\"']?(?:true|false|yes|no|on|off|null|none"
    r"|(?-i:\$[A-Z_][A-Z0-9_]*|\$\{[A-Z_][A-Z0-9_]*\})|\$\([^()\n]{1,500}\))[\"']?(?:[\s,;)\]}]|$))"
)
QUOTED = r"\\\"[^\"]*\"|\"(?:\\.|[^\"\\])*\"|'[^']*'"
# The shell joins quoted pieces: 'it'"'"'s' is one value.
# In a value that starts without quotes, a quote may also close the text around it: 'TOKEN=x' 'y'.
JOINED = r"(?![\"'][\s,;)\]}])" + f"(?:{QUOTED})"
VALUE = (
    rf"(?:{QUOTED})(?:{QUOTED}|[^\s\"',}}])*"
    r"|\$\([^()\n]{1,500}\)[^\s\"']*|`[^`\n]{1,500}`[^\s\"']*"
    rf"|[^\s\"'](?:\\ |[^\s\"']|{JOINED})*"
    r"|[\"'][^\s\"']+"  # The closing quote is missing.
)

_secret_value = re.compile("|".join(SECRET_VALUES))
_after_prefix = re.compile(
    f"({'|'.join([*_OPTIONS, *_SETTINGS, *_OTHERS, _BARE_NAME])})(?:{VALUE})", re.IGNORECASE
)
_after_prefix_in_file = re.compile(
    f"(?:(?:{'|'.join([*_SETTINGS, *_CLEAR_SECRETS_IN_FILE])}){_HARMLESS}"
    f"|{'|'.join([*_OPTIONS, *_OTHERS, _BARE_NAME_IN_FILE])})"
    f"(?:{VALUE})",
    re.IGNORECASE,
)
# max_tokens = 4096
_token_count = re.compile(
    r"(?:tokens|token[_-](?:limit|count|budget))[\"']?\s*[=:]\s*[\"']?\d+(?=[\"']?(?:[\s,;)\]}]|$))",
    re.IGNORECASE,
)
# '--password=two words' or '-ptwo words'
_cookies = re.compile(r"(\bcookie:\s*)[^\"'\n]+", re.IGNORECASE)
_piped = re.compile(
    r"(\b(?:echo|printf)\s)[^\n|]{1,200}+"
    r"(?=\|[^\n|]{0,200}(?:--(?:password-stdin|with-token|stdin)|\bsudo\s[^\n|]{0,50}-S|\bchpasswd)\b)"
)
_quoted_option = re.compile(rf"('--?[\w-]{{0,64}}{SECRET_NAME}=|'-p)[^']*", re.IGNORECASE)

_secret_name = re.compile(
    rf"-{{0,2}}[\w-]{{0,64}}(?:{SECRET_NAME}|(?<!\bby)(?<!\bcom)(?:pass|pwd))", re.IGNORECASE
)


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
    return bool(
        _secret_value.search(text) or _after_prefix_in_file.search(_token_count.sub("", text))
    )


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(name.lower(), pattern) for pattern in patterns)


def redact(text: str) -> str:
    """Replace secret values with `***` and keep the rest of the text."""
    text = _secret_value.sub("***", text)
    text = _cookies.sub(r"\1***", text)
    text = _piped.sub(r"\1*** ", text)
    text = _quoted_option.sub(r"\1***", text)
    return _after_prefix.sub(r"\1***", text)


def redact_arguments(arguments: list[str]) -> str:
    """Return a command without its secrets. Here it is known where each argument ends."""
    safe: list[str] = []
    is_secret = False
    for argument in arguments:
        name, sign, _ = re.split("([=:]|$)", argument, maxsplit=1)  # Also "X-Api-Key: value".
        is_named = bool(_secret_name.fullmatch(name))
        safe.append("***" if is_secret else f"{name}{sign}***" if is_named and sign else argument)
        is_secret = is_named and not sign and name.startswith("-")
    # Programs that rename themselves leave empty arguments behind.
    while safe and not safe[-1]:
        safe.pop()
    return redact(shlex.join(safe)).replace("'***'", "***")
