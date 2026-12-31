import time
from pathlib import Path

import pytest

from aftermath.actions import describe


@pytest.mark.parametrize(
    "command",
    [
        "API_TOKEN=hunter2 deploy",
        "deploy --password hunter2",
        '{"api_key": "hunter2"}',
        "curl -H 'Authorization: Bearer hunter2'",
        "curl -u me:hunter2 example.com",
        "mysql -u root -phunter2 db",
        "sshpass -p hunter2 ssh host",
        "curl -sSu me:hunter2 example.com",
        "docker login -u me -p hunter2",
        "redis-cli -a hunter2 ping",
        "MYSQL_PWD=hunter2 mysqldump",
        "tool --password 'it'\"'\"'s hunter2' x",
        '{"password": "a\\"hunter2"}',
        "DB_PASS=hunter2 migrate",
        "tool '--password=my hunter2'",
        'send "{\\"password\\": \\"hunter2\\"}"',
        "git clone https://me:hunter2@example.com/repo",
        "git clone https://hunter2:@example.com",
        "call 'Bearer hunter2'",
        "npm config set _auth hunter2",
        "curl -s -b 'a=b; session=hunter2' x",
        "curl -H 'Cookie: a=b; session=hunter2' x",
        "http -a me:hunter2 example.com",
        "echo hunter2 | docker login --password-stdin",
        "tool --api-key hunter2",
        "tool --access-key=hunter2",
        "curl -H 'x-api-key: hunter2' -H 'a: b'",
        "curl --proxy-user me:hunter2 x",
        "mysql --port=3306 -phunter2 db",
        "mariadb -u root -phunter2 db",
        "docker login --username my-p x -phunter2",
        "redis-cli -h my-a -p 6379 -a hunter2",
        "curl -A agent -b cookies.txt -b a=hunter2 x",
        "PASSWORD=$'hunter2' x",
        'PASSWORD=ab"hunter2" x',
        "PASSWORD=a\\ hunter2 x",
        "PASSWORD='hunter2",
        "OPENAI_KEY=hunter2 x",
        "echo hunter2 | sudo -S tee x",
        "echo me:hunter2 | chpasswd",
        "twine upload -u __token__ -p hunter2 x",
        "'password' => 'hunter2'",
        'token := "hunter2"',
        "os.environ['API_KEY'] = 'hunter2'",
        "PASSWORD=$(printf %s hunter2) x",
        "gh secret set FOO --body hunter2",
        "mongosh -u me -p hunter2 db",
        "cargo login hunter2",
        "dotnet nuget push x.nupkg -k hunter2",
        "poetry config http-basic.r me hunter2",
        "bundle config set --global r.com me:hunter2",
        "pip install -i https://hunter2hunter2@r.com/simple",
        "redis-server --requirepass hunter2",
        "curl 'https://x.com/a?sig=hunter2'",
        "PASSWORD=`date`hunter2 x",
        "RUBYPASS=hunter2 x",
        "poetry config pypi-token.pypi hunter2",
        "run ['--token', 'hunter2', 'x']",
        "git remote add origin https://me:hunter2@example.com/x",
        "git remote add origin me:hunter2@example.com:x",
        "docker run --name web -e PASSWORD=hunter2 db --password hunter2",
        "npm install x --token hunter2",
        "gem install x -P hunter2",
        "cat > ~/.config/a <<E\npassword = 'hunter2\nE",
        "python3 - <<E\nopen('/tmp/x').write('hunter2')\nE",
        "bash -c 'echo hunter2 | sudo -S true'",
        "gem push -k hunter2 x.gem",
        "openssl enc -k hunter2 -in ~/x",
    ],
)
def test_passwords_are_never_kept(command: str) -> None:
    action = describe("Bash", command, 5)

    assert "hunter" not in str(action)
    assert "aHVudGVy" not in str(action)


def test_recognised_secret_has_no_fingerprint() -> None:
    action = describe("Bash", "x --password hunter2 y", 5)

    assert action.mentions("y")
    assert not action.mentions("hunter2")


@pytest.mark.parametrize(
    ("command", "name"),
    [
        ("npm install -g \\\n  eslint", "eslint"),
        ("npm i -g @scope/name@1.2", "@scope/name"),
        ("pip3.12 install --user 'black[jupyter]>=24'", "black"),
        ("npm i -g user/repo#v1", "repo"),
        ("pip install https://a.b/me/demo/archive/main.zip", "demo"),
        ("cat > a <<E\n" + "x " * 100_000 + "\nE\nnpm i -g eslint", "eslint"),
        ("pip install git+https://github.com/me/demo.git@main", "demo"),
        ("cargo install --git https://github.com/me/ripgrep", "ripgrep"),
        ("docker run -d --name=web -v data:/var/lib x", "web"),
        ("docker run -d --name=web -v data:/var/lib x", "data"),
        ("docker run --mount source=data,target=/x y", "data"),
        ("cd ~ && mv .old .new", "~/.new"),
        ("cd ~ && echo x > .config/a/b", "~/.config/a/b"),
        ("""python3 -c "open('$HOME/.zshrc', 'a')" """, "~/.zshrc"),
        ("touch ~/Library/Application\\ Support/a", "~/Library/Application Support/a"),
        ("bash -lc 'npm i typescript'", "typescript"),
    ],
)
def test_names_can_be_found(command: str, name: str) -> None:
    assert describe("Bash", command, 5).mentions(name)


@pytest.mark.parametrize("name", ["eslint", "config", "", "zshrc", "~/.zshrc"])
def test_similar_names_are_not_mentioned(name: str) -> None:
    assert not describe("Bash", "cat eslint-config a.zshrc", 5).mentions(name)


def test_only_pip_ignores_case_and_signs() -> None:
    action = describe("Bash", "x install Demo_Tool python@3.12 3.13", 5)

    assert action.mentions("demo-tool", is_pip=True)
    assert not action.mentions("demo-tool")
    assert not action.mentions("python@3.13")


def test_path_with_the_real_home_is_the_same(home: Path) -> None:
    assert describe("Bash", f"touch {home}/.zshrc", 5).mentions("~/.zshrc")


@pytest.mark.parametrize(
    ("command", "label"),
    [
        ("cd /x && echo hunter2 | tee y; no-such-program z", "echo, tee"),
        ("X=1 sudo -E env Y=2 echo x", "echo"),
        ("cat > a <<E\nfind x\nE", "cat"),
        ("hunter2", "Bash"),
    ],
)
def test_only_real_programs_are_shown(command: str, label: str) -> None:
    assert describe("Bash", command, 5).label == label


@pytest.mark.parametrize("sign", ["~", "!", "^", "/", "a@", "'", "x "])
def test_long_command_is_fast_enough(sign: str) -> None:
    started = time.monotonic()
    describe("Bash", sign * 1_000_000, 5)

    assert time.monotonic() - started < 5
