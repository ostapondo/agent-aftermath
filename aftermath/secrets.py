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

# A name such as API_KEY, dbPassword or "token", in any setting, option, tag or list.
_NAME = r"""
    (?: (?:api|access|private|secret)[_-]?key | key-data
      | secret | token(?!iz) | password(?!eval) | passwd | passphrase
      | (?<!\bby)(?<!_by)(?<!\bcom)pass(?![a-z]) | pwd(?![a-z]) | requirepass | psk(?![a-z])
      | \bcredentials | npmAuthIdent | _auth\b | \bBUNDLE_\w{1,100}?__
      | (?-i:[A-Z0-9]_(?:KEY|PAT))(?![a-z])
    )[\w-]{0,64}
"""
# What may stand between a name and its value.
_SIGN = r"""
    \\?["']?\]?\s*(?:=>|:=|==?|:)\s*         # NAME=x, "name": x, ['name'] => x
  | ["']\s*,\s*(?=["'])                      # "--name", "x"
  | ["']\s+value\s*=\s*                     # key="name" value="x"
    # <name>x, <name type="a">x, <key>name</key> <string>x
  | (?:(?:\s+\w{1,40}="[^"<>]{0,200}"){1,9} | </\w{1,20}>\s{0,200}<\w{1,20})?>(?!<)
"""
_SPACE = r"""["']?[ \t]+(?:\.[ \t]+)?(?!<)"""  # --name x, name x, (name . "x")
_QUOTED = r"""\\"[^"]*" | "(?:\\.|[^"\\])*" | '[^']*'"""
_VALUE = rf"""
    (?:{_QUOTED}) (?:{_QUOTED} | [^\s"',}}])*
  | \$\([^()\n]{{1,500}}\)[^\s"']* | `[^`\n]{{1,500}}`[^\s"']*
  # The shell joins quoted pieces, but a quote may also close the text around: 'TOKEN=x' 'y'.
  | [^\s"'] (?:\\[ ] | [^\s"'<] | <(?!/) | (?!["'][\s,;)\]}}])(?:{_QUOTED}))*
  | ["'][^\s"']+
"""
_NAMED_VALUE = re.compile(
    f"(?P<name>{_NAME})(?:(?P<sign>{_SIGN})|(?P<space>{_SPACE}))(?P<value>{_VALUE})",
    re.IGNORECASE | re.VERBOSE,
)
_HARMLESS_VALUE = re.compile(
    r"""["']?(?: true|false|yes|no|on|off|null|none|\[\]|\{\}
        | (?-i: \$[A-Z_][A-Z0-9_]* | \$\{[A-Z_][A-Z0-9_]*\} ) | \$\([^()]*\) )["']?[,;)\]}]*""",
    re.IGNORECASE | re.VERBOSE,
)
_COUNT_NAME = re.compile(r"tokens|token[_-](?:limit|count|budget)", re.IGNORECASE)
_LINE_END = re.compile(r"[ \t\r]*(?:#|\n|$)")
_NUMBER = re.compile(r"""["']?\d+["']?[,;)\]}]*""")

# Secrets without a name before them.
_PLAIN = re.compile(
    r"""
    ( (?:authorization|cookie)["']?\s*[=:]\s*["']? )[^"'\n]+
  | ( \bbearer\s+ )(?=[^\s\d]{0,200}\d)[^\s"']+     # A token has digits, unlike an ordinary word.
  | ( ["']auth["']\s*:\s*["'] )[\w+/=]{12,}           # Docker, Podman
  | ( [?&](?:key|sig|signature)= )[^\s"'&]+            # Signed links
    """,
    re.IGNORECASE | re.VERBOSE,
)
_ARGUMENTS = r"(?:[ \t]+[^\s|;&]+){0,20}?[ \t]+"
# The rest of 'text', where Python writes a single quote as '"'"'.
_SINGLE = r"""[^']*(?:'"'"'[^']*)*"""
# The rest of a value whose opening quote may be a part of what comes before.
_REST = rf"""(?: (?<='){_SINGLE} | (?<=")[^"]* | {_VALUE} )"""
_USER = r"""(?!\d+:\d+(?:\s|$))[^\s:="']{1,200}:(?!//)"""
_LOGIN = rf"""(?: (?<='){_USER}{_SINGLE} | (?<="){_USER}[^"]* | {_USER}(?:{_VALUE}) )"""
# Commands that take a password in a short option, or without any.
_IN_COMMAND = re.compile(
    rf"""
    # curl -u user:password, but not docker run -u 1000:1000 or pip install --user git+https://x
    ( \s(?:-u|--(?:proxy-)?user)[\s=]*["']? ){_LOGIN}
  | ( \bcurl{_ARGUMENTS}-[a-z]{{1,5}}u\s*["']? ){_LOGIN}
  | ( \bhttps?{_ARGUMENTS}(?:-a|--auth)[\s=]*["']? ){_LOGIN}
  | ( \bcurl{_ARGUMENTS}(?:-[a-z]{{0,5}}b|--cookie)[\s=]*["']? )
      (?: (?<=')[^'=]{{1,200}}={_SINGLE}
        | (?<=")[^"=]{{1,200}}=[^"]* | [^\s:="']{{1,200}}=(?:{_VALUE}) )
    # The whole argument is quoted: '-pmy password'
  | ( \b(?:mysql|mariadb|mongo|sshpass|login|twine)\w*{_ARGUMENTS}'-p ){_SINGLE}
  | ( \b(?:mysql|mariadb)\w*{_ARGUMENTS}-p )(?:{_VALUE})
  | ( \b(?:mongo\w*|sshpass|login|twine){_ARGUMENTS}-p\s*["']? ){_REST}
  | ( \b(?:redis-cli|nuget){_ARGUMENTS}-[ak]\s+["']? ){_REST}
  | ( \bsecret\s+set{_ARGUMENTS}(?:-b\s*|--body[\s=]+)["']? ){_REST}
  | ( \bsecret\s+set{_ARGUMENTS}'(?:-b|--body=) ){_SINGLE}
  | ( \b(?:cargo\s+login|pypi-token\.\S{{1,200}}|http-basic\.\S{{1,200}}\s+\S{{1,200}})
      \s+(?!-)["']? ){_REST}
  | ( \bbundle\s+config\s+(?:(?:set|--\w{{1,20}})\s+){{0,3}}\S{{1,200}}\s+["']? ){_LOGIN}
    # An option and its value in one quoted argument, or on two lines
  | ( '--?[\w-]{{0,64}}(?:password|secret|token|-key)= )[^'\n]*
  | ( (?:^|\n)[ \t]{{0,200}}--[\w-]{{0,64}}(?:password|secret|token|-key)\n\s{{0,200}} )\S+
    # echo password | sudo -S
  | ( \b(?:echo|printf)\s )[^\n|]{{1,200}}(?=\|[^\n|]{{0,200}}
      (?:--(?:password-stdin|with-token|stdin)|\bsudo\s[^\n|]{{0,50}}-S|\bchpasswd)\b)
    """,
    re.IGNORECASE | re.VERBOSE,
)
_secret_value = re.compile("|".join(SECRET_VALUES))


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
        _secret_value.search(text)
        or _PLAIN.search(text)
        or _IN_COMMAND.search(text)
        or any(_is_secret(found) for found in _NAMED_VALUE.finditer(text))
    )


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(name.lower(), pattern) for pattern in patterns)


def _is_secret(found: re.Match[str]) -> bool:
    """Tell a secret from an ordinary setting or a sentence about secrets."""
    name, value = found["name"], found["value"]
    if _HARMLESS_VALUE.fullmatch(value):
        return False
    if _COUNT_NAME.search(name) and _NUMBER.fullmatch(value):
        return False  # max_tokens = 4096
    if found["sign"]:
        return True
    text = found.string
    line_start = text.rfind("\n", max(0, found.start() - 300), found.start()) + 1
    before = text[max(line_start, found.start() - 300) : found.start()]
    if re.search(r"(?:login|user|username)\s+\S+\s+$", before):
        return True
    if name.lower() in ("pass", "pwd") and re.search(r"(?:^|\s)$", before):
        return False  # An ordinary word: tests must pass 100% of the time.
    return bool(
        value[0] in "\"'"
        or re.search(r"--[\w-]*$", before)
        or re.search(r"\bset\s+(?:-\w+\s+)*\w*$", before)  # fish
        or (re.search(r"\d", value) and not value.isdigit())
        # A line of its own: "smtp_password x"
        or (re.search(r"^\W*[\w-]*$", before) and _LINE_END.match(text, found.end()))
    )


def redact(text: str) -> str:
    """Replace secret values with `***` and keep the rest of the text."""

    def hide(found: re.Match[str]) -> str:
        if not _is_secret(found):
            return found[0]
        return found[0].removesuffix(found["value"]) + "***"

    text = _secret_value.sub("***", text)
    for pattern in (_PLAIN, _IN_COMMAND):
        text = pattern.sub(lambda found: f"{found[found.lastindex or 0]}***", text)
    return _NAMED_VALUE.sub(hide, text)


def redact_arguments(arguments: list[str]) -> str:
    """Return a command without its secrets. Here it is known where each argument ends."""
    safe: list[str] = []
    is_secret = False
    for argument in arguments:
        name, sign, _ = re.split("([=:]|$)", argument, maxsplit=1)  # Also "X-Api-Key: value".
        is_named = bool(re.fullmatch(rf"[\w-]{{0,64}}?{_NAME}", name, re.I | re.X))
        safe.append("***" if is_secret else f"{name}{sign}***" if is_named and sign else argument)
        is_secret = is_named and not sign and name.startswith("-")
    # Programs that rename themselves leave empty arguments behind.
    while safe and not safe[-1]:
        safe.pop()
    return redact(shlex.join(safe)).replace("'***'", "***")
