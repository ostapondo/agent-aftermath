"""Remember what the agent has mentioned, without keeping its words.

A command may hold a password in any form. So only fingerprints of its words are stored: enough to
ask later whether "eslint" or "~/.zshrc" was mentioned, but the command cannot be read again.
Recognised secrets are left out even so, because a simple password could be guessed from its
fingerprint.
"""

import hashlib
import re
import shutil
from collections.abc import Iterator
from typing import NamedTuple

from aftermath.secrets import redact

_MAX_LENGTH = 100_000
_MAX_FOLDERS = 20
# What stands around names: spaces, quotes, operators, and the signs in data:/x and black[a]>=24.
_AROUND_NAMES = re.compile(r"[\s\\\"'`;|&<>(){}\[\],=:#*?]+|(?<![~!^])[~!^]+(?==)")
_AROUND_COMMANDS = re.compile(r"[;|&()\n]+")
# What may come before the name of a program.
_BEFORE_PROGRAM = re.compile(r"\s*(?:(?:sudo|env|-\S+|\w+=\S*)\s+)*")


class Action(NamedTuple):
    moment: float
    # The programs or the tool, to tell a person where a name was mentioned.
    label: str
    fingerprints: frozenset[str]

    def mentions(self, name: str, *, is_pip: bool = False) -> bool:
        words = [_without_home(word) for word in _AROUND_NAMES.split(name)]
        forms = [_pip_form(word) if is_pip else word for word in words if word]
        return bool(forms) and all(
            _fingerprint(form, self.moment) in self.fingerprints for form in forms
        )


def describe(tool: str, text: str, moment: float) -> Action:
    if len(text) > _MAX_LENGTH:  # The middle is most likely the content of a file.
        text = f"{text[: _MAX_LENGTH // 2]}\n{text[-_MAX_LENGTH // 2 :]}"
    text = redact(text)
    names = set(_names(text))
    forms = names | {_pip_form(name) for name in names}
    label = ", ".join(_programs(text)) or tool or "a tool"
    return Action(moment, label, frozenset(_fingerprint(form, moment) for form in forms))


def _names(text: str) -> Iterator[str]:
    """Yield every word, and the parts and the ends of every path: a, b, c, a/b/c and b/c."""
    for word in _AROUND_NAMES.split(text):
        path = _without_home(word)
        without_version = re.split(r"(?<=\w)@", path)[0]  # eslint@9
        for name in {path, without_version, without_version.removesuffix(".git")}:
            folders = name.split("/")[-_MAX_FOLDERS:]
            yield from folders
            yield from ("/".join(folders[start:]) for start in range(len(folders)))


def _without_home(path: str) -> str:
    """Write a path in one way: "~/a", "$HOME/a" and "./a" are the same."""
    return "/".join(x for x in path.split("/") if x not in ("", "~", "$HOME", "HOME", ".", ".."))


def _pip_form(name: str) -> str:
    """Write a name like pip compares it, and unlike any other name."""
    return "pip " + re.sub(r"[-_.]+", "-", name).lower()


def _fingerprint(name: str, moment: float) -> str:
    # The moment is a salt, so that equal words look different in every action.
    return hashlib.sha256(f"{moment} {name}".encode(errors="replace")).hexdigest()[:12]


def _programs(command: str) -> list[str]:
    """Return the names of the programs that a command starts. Only real ones are safe to show."""
    command = command.partition("<<")[0]  # What follows is probably the content of a file.
    found = []
    for part in _AROUND_COMMANDS.split(command)[:20]:
        program = _BEFORE_PROGRAM.sub("", part, count=1).partition(" ")[0]
        if "/" not in program and program != "cd" and shutil.which(program):
            found.append(program)
    return list(dict.fromkeys(found))[:5]
