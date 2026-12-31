import re
import time
from pathlib import Path

import pytest

from aftermath.secrets import is_secret_file, redact, redact_arguments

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
    "ASIA" + "A" * 16,
    "ya29." + "a" * 30,
    "dop_v1_" + "a" * 64,
    "hvs." + "a" * 24,
    "dapi" + "0" * 32,
    "shpat_" + "0" * 32,
    "123456789:" + "a" * 35,
    "discord.com/api/webhooks/" + "1/abc",
    "hooks.slack.com/services/" + "T0/B0/abc",
]


@pytest.mark.parametrize("token", TOKENS)
def test_known_tokens_are_removed(token: str) -> None:
    assert redact(f"deploy {token} now") == "deploy *** now"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("API_TOKEN=hunter2 deploy", "API_TOKEN=*** deploy"),
        ("deploy --password hunter2", "deploy --password ***"),
        ('{"api_key": "hunter2"}', '{"api_key": ***}'),
        ("curl -u me:hunter2 example.com", "curl -u *** example.com"),
        ("MYSQL_PWD=hunter2 mysqldump", "MYSQL_PWD=*** mysqldump"),
        ("tool --password 'it'\"'\"'s hunter2' x", "tool --password *** x"),
        ('{"password": "a\\"hunter2"}', '{"password": ***}'),
        ("DB_PASS=hunter2 migrate", "DB_PASS=*** migrate"),
        ('send "{\\"password\\": \\"hunter2\\"}"', 'send "{\\"password\\": ***}"'),
        ("git clone https://me:hunter2@example.com/repo", "git clone https://***@example.com/repo"),
        ("psql postgres://me:hunt@er2@host/db", "psql postgres://***@host/db"),
        ("git clone https://hunter2:@example.com", "git clone https://***@example.com"),
        ("psql postgres://me:hunt/er2@host/db", "psql postgres://***@host/db"),
        ("call 'Bearer hunter2'", "call 'Bearer ***'"),
        ("npm config set _auth hunter2", "npm config set _auth ***"),
        ("tool --api-key hunter2", "tool --api-key ***"),
        ("tool --access-key=hunter2", "tool --access-key=***"),
        ("curl -H 'x-api-key: hunter2' -H 'a: b'", "curl -H 'x-api-key: ***' -H 'a: b'"),
        ("curl --proxy-user me:hunter2 x", "curl --proxy-user *** x"),
        ("PASSWORD=$'hunter2' x", "PASSWORD=*** x"),
        ('PASSWORD=ab"hunter2" x', "PASSWORD=*** x"),
        ("PASSWORD=a\\ hunter2 x", "PASSWORD=*** x"),
        ("PASSWORD='hunter2", "PASSWORD=***"),
        ("OPENAI_KEY=hunter2 x", "OPENAI_KEY=*** x"),
        ("'password' => 'hunter2'", "'password' => ***"),
        ('token := "hunter2"', "token := ***"),
        ("os.environ['API_KEY'] = 'hunter2'", "os.environ['API_KEY'] = ***"),
        (
            "pip install -i https://hunter2hunter2@r.com/simple",
            "pip install -i https://***@r.com/simple",
        ),
        ("redis-server --requirepass hunter2", "redis-server --requirepass ***"),
        ("curl 'https://x.com/a?sig=hunter2'", "curl 'https://x.com/a?sig=***'"),
        ("RUBYPASS=hunter2 x", "RUBYPASS=*** x"),
        ("run ['--token', 'hunter2', 'x']", "run ['--token', ***, 'x']"),
        ("curl -H 'Authorization: Bearer hunter2'", "curl -H 'Authorization: ***'"),
        ("curl -H 'Cookie: a=b; session=hunter2' x", "curl -H 'Cookie: ***' x"),
        ('{"auth": "aHVudGVyMjpodW50ZXIy"}', '{"auth": "***"}'),
        ("docker run -u 1000:1000 x", "docker run -u 1000:1000 x"),
        ("pip install --user 'black==24'", "pip install --user 'black==24'"),
        ("pip install --user git+https://a.b/c", "pip install --user git+https://a.b/c"),
        ("mysql -u root -phunter2 db", "mysql -u root -p*** db"),
        ("bash -c 'mysql -phunter2'", "bash -c 'mysql -p***'"),
        ("mongosh -u me -p hunter2", "mongosh -u me -p ***"),
        ("sshpass -p hunter2 ssh x", "sshpass -p *** ssh x"),
        ("docker login -u me -p hunter2", "docker login -u me -p ***"),
        ("docker run -p 80:80 x", "docker run -p 80:80 x"),
        ("redis-cli -h x -a hunter2", "redis-cli -h x -a ***"),
        ("curl -sSu me:hunter2 x", "curl -sSu *** x"),
        ("curl -s -b 'a=b; session=hunter2' x", "curl -s -b '***' x"),
        ("cargo login hunter2", "cargo login ***"),
        ("gh secret set NAME --body hunter2", "gh secret set NAME --body ***"),
        ("poetry config http-basic.x me hunter2", "poetry config http-basic.x me ***"),
        ("bundle config set --global r.com me:hunter2", "bundle config set --global r.com ***"),
        ("tool '--password=my hunter2'", "tool '--password=***'"),
        ("echo hunter2 | sudo -S tee x", "echo ***| sudo -S tee x"),
        ("echo me:hunter2 | chpasswd", "echo ***| chpasswd"),
    ],
)
def test_only_the_secret_part_is_removed(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "npm install -g eslint",
        "git push",
        "sort_key=name x",
        "npm i --registry http://localhost:4873/@me/x",
        "git clone https://somebody-long@example.com/repo",
        "pip install tokenizers",
    ],
)
def test_ordinary_text_stays_readable(text: str) -> None:
    assert redact(text) == text


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".npmrc", True),
        ("id_ed25519", True),
        ("My-Token.txt", True),
        (".vault_password", True),
        ("auth.json", True),
        ("auth.toml", True),
        (".bunfig.toml", True),
        (".condarc", True),
        (".gemrc", True),
        (".yarnrc", True),
        ("gradle.properties", True),
        ("NuGet.Config", True),
        ("pip.conf", True),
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
        '{"auths": {"ghcr.io": {"auth": "bWU6aHVudGVyMg=="}}}',
        '<Pass encoding="base64">aHVudGVyMg==</Pass>',
        "export BUNDLE_GEMS__CONTRIBSYS__COM=me:hunter2",
        "export GITLAB_PAT=hunter2",
        "os.environ['API_KEY'] = 'hunter2'",
        "client-key-data: aHVudGVyMg==",
        "npmAuthIdent: aHVudGVyMg==",
        "machine example.com login me password hunter2",
        "tool --password hunter",
        "set -gx MY_TOKEN hunter",
        "password = 123456",
        '{"refresh_token": "1//0gFAKE"}',
        "token = 4/0AXfake",
        "access_token: 123456789",
        "password hunterpass",
        "password hunterpass\r\nuser me",
        "password hunterpass # work",
        "machine h login me password hunterpass port 587",
        "user me password hunterpass",
        "smtp_password hunterpass",
        "client_secret hunterpass",
        'token "hunterpass"',
        '(password . "hunterpass")',  # Emacs
        "auth_token hunterpass",
        "  password 123456789\nuser x",
        'password "hunterpass"',
        '"password" "hunterpass"',
        "machine h login u password hunterpass",
        '<add key="password" value="hunterpass" />',
        "max_tokens = 1\ntoken = hunter2",
    ],
)
def test_secret_files_are_recognised_by_content(content: str) -> None:
    assert is_secret_file(Path("settings.conf"), content.encode())
    assert is_secret_file(Path("settings.conf"), content.encode("utf-16"))


@pytest.mark.parametrize(
    "content",
    [
        "PasswordAuthentication no",
        "Never commit secrets or tokens to the repository.",
        "# Password prompts use pinentry",
        '{"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "32000", "max_tokens": 4096}',
        "tool_output_token_limit = 1000",
        "tokenizer = cl100k",
        "bypass = maybe\ncompass: north",
        "export OPENAI_API_KEY=\"$(security find-generic-password -s 'openai' -w)\"",
        "export OPENAI_API_KEY=$WORK_KEY",
        "save_password = false",
        "git_credentials: ask",
        'passwordeval "gpg -d mail.gpg"',
        '{"passwords": []}',
        "PasswordAuthentication yes\nUser me",
        "Ask for the password first",
    ],
)
def test_ordinary_files_are_not_secret(content: str) -> None:
    assert not is_secret_file(Path("settings.conf"), content.encode())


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
        "eyJaaaaaaaaaaaa-",
        "BUNDLE_a__",
        "bundle config ",
        "set -g ",
        "secret set ",
        "$(",
        "`",
        "tokens=1",
        "a1",
        "://1",
        "login a ",
        "a_password ",
        "\n#",
        "<pass ",
        "-",
    ],
)
def test_long_lines_are_fast(piece: str) -> None:
    started = time.process_time()  # Other tests at the same time do not count.

    text = piece * (200_000 // len(piece))
    redact(text)
    is_secret_file(Path("settings.conf"), text.encode())

    assert time.process_time() - started < 3


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["db", "--password=it's hunter2"], "db '--password=***'"),
        (["db", "--db-password", "it's -hunter2", "x"], "db --db-password *** x"),
        (["env", "PASSWORD=two words"], "env 'PASSWORD=***'"),
        (["x", "--db-pass=a b"], "x '--db-pass=***'"),
        (["curl", "-H", "X-Api-Key: ab cd"], "curl -H 'X-Api-Key:***'"),
        (["next-server (v15)", "", ""], "'next-server (v15)'"),
        (["node", "server.js", "--port=1"], "node server.js --port=1"),
    ],
)
def test_arguments_of_a_process(arguments: list[str], expected: str) -> None:
    assert redact_arguments(arguments) == expected


@pytest.mark.parametrize(
    "text",
    [
        "alias a='curl -u me:\"hunter2\" https://x'",
        'mysql -uroot -p"hunter2" db',
        'curl -b s="hunter2" x',
        'x --user me:"my hunter2"',
        'http -a me:"hunter2" x',
        "http -a me:hunter2 x",
        "gh secret set X --repo a/b --body hunter2",
        "gh secret set X -R a/b --body=hunter2",
        "gh secret set X -bhunter2",
        "gh secret set X --body -hunter2",
        "DB_PASS=<hunter2",
        "password=<hunter2>",
        '<password type="x">hunter2</password>',
        "<password>hunter2</password>",
        'curl -sSu "me:my hunter2" x',
        'poetry config http-basic.x me "my hunter2"',
        "DB_PASS hunter2",
        "set -gx DB_PASS hunterx",
        "user me pass hunter2",
        "tool --pass hunterx",
        "smtp_pass hunterx",
        "mysql -phun<hunter2 x",
    ],
)
def test_passwords_in_commands_and_settings_are_recognised(text: str) -> None:
    assert "hunter" not in redact(text)
    assert is_secret_file(Path("x"), text.encode())


@pytest.mark.parametrize(
    "arguments",
    [
        ["mysql", "-uroot", "-pmy hunter2", "db"],
        ["docker", "login", "-u", "me", "-phun$ter2"],
        ["sshpass", "-p", "my hunter2"],
        ["redis-cli", "-a", "my hunter2"],
        ["mongosh", "-p", "my'hunter2"],
        ["mysql", "-pit's hunter2"],
        ["twine", "upload", "-p", "my hunter2"],
        ["cargo", "login", "my hunter2"],
        ["curl", "-u", "me:my hunter2"],
        ["curl", "-u", "me:it's hunter2"],
        ["gh", "secret", "set", "X", "-bmy hunter2"],
        ["gh", "secret", "set", "X", "--body=my hunter2"],
        ["curl", "-b", "s=my hunter2"],
        ["http", "-a", "me:my hunter2"],
        ["sshpass", "-p", "<hunter2"],
        ["sshpass", "-pmy hunter2"],
    ],
)
def test_quoted_arguments_are_hidden_whole(arguments: list[str]) -> None:
    assert not re.search("hun|ter2", redact_arguments(arguments))


@pytest.mark.parametrize(
    "text",
    [
        'Always pass "--yes" to npm.',
        "Tests must pass 100% of the time",
        "Pass 'x' to the function.",
        "pass -n4 to pytest",
        'alias up="rsync -a host:/x ."',
        "ls -a foo:bar",
        "npm run -a test:unit",
        "docker cp -a web:/x .",
        "docker run -u 1000:1000 x",
        "docker login --help",
        "twine upload x",
        "cargo login --help",
        "<password></password>",
        "lut_bypass_mask=0x400",
        "it is a low-pass filter,",
        "'--git-keyid=[key to sign with]:GPG key:'",
        ".Cm --keychain\noption. Otherwise",
        "token > file",
    ],
)
def test_ordinary_text_is_not_secret(text: str) -> None:
    assert not is_secret_file(Path("x"), text.encode())
