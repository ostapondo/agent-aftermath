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
        ("psql postgres://me:hunt@er2@host/db", "psql postgres://***@host/db"),
        ("git clone https://hunter2:@example.com", "git clone https://***@example.com"),
        ("psql postgres://me:hunt/er2@host/db", "psql postgres://***@host/db"),
        ("call 'Bearer hunter2'", "call 'Bearer ***'"),
        ("npm config set _auth hunter2", "npm config set _auth ***"),
        ("curl -s -b 'a=b; session=hunter2' x", "curl -s -b *** x"),
        ("curl -H 'Cookie: a=b; session=hunter2' x", "curl -H 'Cookie: ***' x"),
        ("http -a me:hunter2 example.com", "http -a *** example.com"),
        (
            "echo hunter2 | docker login --password-stdin",
            "echo *** | docker login --password-stdin",
        ),
        ("tool --api-key hunter2", "tool --api-key ***"),
        ("tool --access-key=hunter2", "tool --access-key=***"),
        ("curl -H 'x-api-key: hunter2' -H 'a: b'", "curl -H 'x-api-key: ***' -H 'a: b'"),
        ("curl --proxy-user me:hunter2 x", "curl --proxy-user *** x"),
        ("mysql --port=3306 -phunter2 db", "mysql --port=3306 -p*** db"),
        ("mariadb -u root -phunter2 db", "mariadb -u root -p*** db"),
        ("docker login --username my-p x -phunter2", "docker login --username my-p x -p***"),
        ("redis-cli -h my-a -p 6379 -a hunter2", "redis-cli -h my-a -p 6379 -a ***"),
        ("curl -A agent -b cookies.txt -b a=hunter2 x", "curl -A agent -b cookies.txt -b *** x"),
        ("PASSWORD=$'hunter2' x", "PASSWORD=*** x"),
        ('PASSWORD=ab"hunter2" x', "PASSWORD=*** x"),
        ("PASSWORD=a\\ hunter2 x", "PASSWORD=*** x"),
        ("PASSWORD='hunter2", "PASSWORD=***"),
        ("OPENAI_KEY=hunter2 x", "OPENAI_KEY=*** x"),
        ("run ['--token', 'hunter2', 'x']", "run ['--token', ***, 'x']"),
    ],
)
def test_only_the_secret_part_is_removed(command: str, expected: str) -> None:
    assert redact(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        "npm install -g eslint",
        "ls ~/.ssh",
        "git push",
        "docker run -u 1000:1000 x",
        "sort_key=name x",
        "curl -b cookies.txt x",
        "npm i --registry http://localhost:4873/@me/x",
    ],
)
def test_ordinary_commands_stay_readable(command: str) -> None:
    assert redact(command) == command


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".npmrc", True),
        ("id_ed25519", True),
        ("My-Token.txt", True),
        (".vault_password", True),
        (".zshrc", False),
    ],
)
def test_secret_files_are_recognised_by_name(name: str, expected: bool) -> None:
    assert is_secret_file(Path(name), b"alias ll='ls -l'") is expected


@pytest.mark.parametrize(
    "content",
    [
        "pass = hunter2",
        "-----BEGIN PGP PRIVATE KEY BLOCK-----",
        'x = "token"\ntoken: y',
        "<key>API_KEY</key>\n\t<string>hunter2</string>",
        "<string>--api-key</string>\n<string>hunter2</string>",
        "<db.password>hunter2</db.password>",
        'args = ["--api-key", "hunter2"]',
    ],
)
def test_secret_files_are_recognised_by_content(content: str) -> None:
    assert is_secret_file(Path("settings.conf"), content.encode())
    assert is_secret_file(Path("settings.conf"), content.encode("utf-16"))


def test_secret_files_are_recognised_by_their_place(home: Path) -> None:
    (home / "link").symlink_to(home / "my-token")

    assert is_secret_file(home / "link", b"hunter2")
    assert is_secret_file(home / ".config/app/secrets/main/db", b"hunter2")
    assert not is_secret_file(home / ".config/app/main/db", b"hunter2")
    # Folders outside the home folder say nothing about the file.
    assert not is_secret_file(Path("/secrets/codex/config.toml"), b"x")


@pytest.mark.parametrize(
    "piece",
    [
        "a",
        "a-",
        "token",
        "--token'",
        "<",
        "pass",
        "://",
        "mysql ",
        "'-",
        "sk-",
        " -u=",
        '\\"',
        "login ",
        "curl ",
        "http ",
        "echo ",
        "bearer ",
        "cookie:",
        "://a:",
    ],
)
def test_long_lines_are_fast(piece: str) -> None:
    started = time.process_time()  # Other tests at the same time do not count.

    redact(piece * (200_000 // len(piece)))

    assert time.process_time() - started < 2
