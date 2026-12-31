import time
from pathlib import Path

import pytest

from aftermath.secrets import is_secret_file, redact

# Joined from two parts, so that secret scanners do not take them for real tokens.
TOKENS = [
    "sk-" + "a" * 20,
    "ghp_" + "a" * 36,
    "github_pat_" + "a" * 30,
    "npm_" + "a" * 36,
    "xoxb-" + "1" * 12,
    "AKIA" + "A" * 16,
    "glpat-" + "a" * 20,
    "eyJ" + "a" * 20 + ".abc.def",
    "AIza" + "a" * 35,
    "AGE-SECRET-KEY-1" + "A" * 20,
    "hf_" + "a" * 24,
    "pypi-" + "A" * 24,
    "SG." + "a" * 22 + "." + "b" * 43,
]


@pytest.mark.parametrize("token", TOKENS)
def test_known_tokens_are_removed(token: str) -> None:
    assert redact(f"deploy {token} now") == "deploy *** now"


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("API_TOKEN=hunter2 deploy", "API_TOKEN=*** deploy"),
        ("deploy --password hunter2", "deploy --password ***"),
        ('{"api_key": "hunter2"}', '{"api_key": ***}'),
        ("curl -H 'Authorization: Bearer hunter2'", "curl -H 'Authorization: Bearer ***'"),
        ("curl -H 'Authorization: Basic aHVudGVyMg=='", "curl -H 'Authorization: Basic ***'"),
        ("curl -u me:hunter2 example.com", "curl -u *** example.com"),
        ("mysql -u root -phunter2 db", "mysql -u root -p*** db"),
        ("sshpass -p hunter2 ssh host", "sshpass -p *** ssh host"),
        ("curl -sSu me:hunter2 example.com", "curl -sSu *** example.com"),
        ("docker login -u me -p hunter2", "docker login -u me -p ***"),
        ("redis-cli -a hunter2 ping", "redis-cli -a *** ping"),
        ("MYSQL_PWD=hunter2 mysqldump", "MYSQL_PWD=*** mysqldump"),
        ("""tool --password 'it'"'"'s hunter2' x""", "tool --password *** x"),
        (r"""{"password": "a\"hunter2"}""", '{"password": ***}'),
        ("DB_PASS=hunter2 migrate", "DB_PASS=*** migrate"),
        ("tool '--password=my hunter2'", "tool '--password=***'"),
        (r'send "{\"password\": \"hunter2\"}"', r'send "{\"password\": ***}"'),
        ("git clone https://me:hunter2@example.com/repo", "git clone https://***@example.com/repo"),
    ],
)
def test_only_the_secret_part_is_removed(command: str, expected: str) -> None:
    assert redact(command) == expected


@pytest.mark.parametrize(
    "command", ["npm install -g eslint", "ls ~/.ssh", "git push", "docker run -u 1000:1000 x"]
)
def test_ordinary_commands_stay_readable(command: str) -> None:
    assert redact(command) == command


@pytest.mark.parametrize(
    ("name", "expected"),
    [(".npmrc", True), ("id_ed25519", True), ("My-Token.txt", True), (".zshrc", False)],
)
def test_secret_files_are_recognised_by_name(name: str, expected: bool) -> None:
    assert is_secret_file(Path(name), b"alias ll='ls -l'") is expected


@pytest.mark.parametrize(
    "content", ["pass = hunter2", "-----BEGIN PGP PRIVATE KEY BLOCK-----", 'x = "token"\ntoken: y']
)
def test_secret_files_are_recognised_by_content(content: str) -> None:
    assert is_secret_file(Path("settings.conf"), content.encode())


@pytest.mark.parametrize(
    "piece", ["a", "a-", "token", "pass", "://", "mysql ", "'-", "sk-", " -u=", '\\"', "login "]
)
def test_long_lines_are_fast(piece: str) -> None:
    started = time.monotonic()

    redact(piece * (200_000 // len(piece)))

    assert time.monotonic() - started < 2
