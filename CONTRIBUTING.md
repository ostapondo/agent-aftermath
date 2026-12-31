# Contributing

Small first pull requests are welcome, and so are reports of things that `aftermath` missed.

## Setup

You need [uv](https://docs.astral.sh/uv/) and `make`.

```bash
make format         # format the code
make -j3 check      # everything that CI runs; must pass
```

## Add a package manager

1. Add an entry to `MANAGERS` in `aftermath/collectors/packages.py`: the command that lists the
   packages, a function that reads its output, and the command that uninstalls one package.
   `_parse_lines` already reads lines such as `ripgrep 14.1.0`. If the manager keeps its list in a
   file, read that instead with `PackageFiles`, and test it in `tests/test_packages.py`.
2. Add a fake version of the program to `FAKE_TOOLS` in `tests/conftest.py`.
3. Extend `test_packages_are_listed` in `tests/test_collectors.py` with real sample output.

The list command must not change anything or use the network.

## Add a coding agent

`aftermath/agents/` has one module per agent. The rest of the code knows no agent by name.

1. Describe the agent in `aftermath/agents/<agent>.py`. `Agent` in `agent.py` explains every field;
   what you leave out works like in Claude Code. `qwen_code.py` is the shortest example.
2. Add it to `AGENTS` in `aftermath/agents/__init__.py`, and to the table in the README.
3. Test in `tests/agents/test_<agent>.py` what is special about it, with real sample input.
   `test_agents.py` checks the rest for every agent.
4. Open an issue with the steps to test it, like [this one](https://github.com/ostapondo/agent-aftermath/issues/37), and link it in the README.

An agent without command hooks may have plugins: see `plugin_file.py` and the JavaScript in
`aftermath/agents/plugins/`. `tests/agents/javascript.py` runs them in a small
imitation of the agent.

An agent fits if it can run a command when a session starts, when it uses a tool and when it is done,
and if the last one can send it back to work. Link its documentation in the pull request.

## Test a coding agent

Most agents were added from their documentation, without using them. The table in the README links an
issue with steps for each one. Follow them and comment with your versions and what happened.

- All steps work: change "not yet" to "yes" in the README in a pull request that closes the issue.
- Something is different: say what happened instead, without secrets. A fix with a test is welcome.
- An agent has changed its hooks since: open an issue with a link to its documentation.

## Watch another file

Add its path to `WATCHED` in `aftermath/collectors/files.py`, with a test. Avoid files that programs
rewrite all the time, because they would be reported after every session.

## Pull requests

- One addition or fix per pull request, with a test.
- Follow [AGENTS.md](AGENTS.md); its safety rules matter most.
- Code written with AI is welcome if you understand it and have run it yourself.
