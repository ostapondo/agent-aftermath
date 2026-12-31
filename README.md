# agent-aftermath

**See what your AI coding agent left behind on your computer, and clean it up.**

The agent says "done", but outside the files of your project there may still be:

- **processes**: a dev server that still runs and holds port 3000
- **git worktrees**: forgotten copies of the project, some with uncommitted changes
- **Docker**: containers and volumes from a test
- **packages**: global installs from npm, pip, Homebrew and others
- **downloads**: versions of Node or Python, test browsers, AI models
- **settings**: new lines in `~/.zshrc`, programs that start at login

`git status` shows none of this. `aftermath` does:

```console
$ aftermath run -- claude
files
  ~  ~/.zshrc
processes
  +  node server.js :3000 (pid 4821)  started by the agent
worktrees
  +  /Users/you/code/shop-fix-login [fix-login], has uncommitted changes
npm
  +  eslint 9.1.0
```

[Supported agents](#quick-start) can check themselves after every task and clean up or explain what they left.
You can restore files with `aftermath undo`; for most other leftovers it prints the command to run.

## Quick start

For Linux and macOS. Needs [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/ostapondo/agent-aftermath
aftermath install-hooks
```

New sessions of these agents now check themselves after every task:

| Agent | Tested in real use | Good to know |
|---|---|---|
| Claude Code | yes | |
| Codex | yes | Approve the hooks first: type `/hooks` |
| Qwen Code | [not yet](https://github.com/ostapondo/agent-aftermath/issues/37) | |
| Factory Droid | [not yet](https://github.com/ostapondo/agent-aftermath/issues/38) | |
| Gemini CLI | [not yet](https://github.com/ostapondo/agent-aftermath/issues/39) | Works only in folders that you trust: type `/permissions` |
| OpenCode | [not yet](https://github.com/ostapondo/agent-aftermath/issues/40) | Needs version 2.4 or newer |
| Amp | [not yet](https://github.com/ostapondo/agent-aftermath/issues/41) | `amp -x` also needs `--plugin-ready-timeout` |
| Antigravity CLI | [not yet](https://github.com/ostapondo/agent-aftermath/issues/42) | The Antigravity app and IDE use the same hooks |
| Kimi Code | [not yet](https://github.com/ostapondo/agent-aftermath/issues/43) | |
| Goose | [not yet](https://github.com/ostapondo/agent-aftermath/issues/44) | |
| Kiro CLI | [not yet](https://github.com/ostapondo/agent-aftermath/issues/45) | Kiro IDE uses the same hooks; sessions with `--v2` have none |
| GitHub Copilot CLI | [not yet](https://github.com/ostapondo/agent-aftermath/issues/46) | Also checks sessions with the Copilot harness in VS Code |
| Cursor (Grok Build) | [not yet](https://github.com/ostapondo/agent-aftermath/issues/47) | Uses the hooks of Claude Code if you have it. Keep "Include Third-Party Plugins, Skills, and Other Configs" on in its settings |
| Grok Build in the terminal | [not yet](https://github.com/ostapondo/agent-aftermath/issues/48) | Uses the hooks of Claude Code if you have it. Do not turn them off under `[compat.claude]` in its settings |
| Devin CLI | [not yet](https://github.com/ostapondo/agent-aftermath/issues/49) | Uses the hooks of Claude Code if you have it. Do not set `read_config_from.claude` to `false`. Without Claude Code, `~/.config/devin/config.json` must not have comments |

After an upgrade, run `aftermath install-hooks` again.

Do you use an agent that says "not yet"? Follow the link and [help test it](CONTRIBUTING.md#test-a-coding-agent);
it takes about ten minutes.

**Another agent, or no hooks?** Run it through `aftermath`:

```bash
aftermath run -- <agent>
```

To let that agent check itself too, add this to its `AGENTS.md`:

```markdown
Before you say you are done, run `aftermath check`.
Exit code 1 means you left something behind: clean it up or explain why it stays.
```

## What it checks

| | |
|---|---|
| Settings | shell, Git, SSH, coding agents, `~/.config`, package managers, logins to clouds and registries |
| Programs | `~/.local/bin`, `~/bin`, and what Go, Deno and Dart install |
| Autostart | LaunchAgents, systemd user units, cron |
| Packages | Homebrew, npm, pnpm, Yarn 1, Bun, pip, uv, pipx, Cargo, RubyGems, Composer, .NET tools |
| Downloads | versions of Node, Python, Ruby, Rust, Java, Go and .NET from their version managers, browsers of Playwright and Puppeteer, models of Hugging Face and Ollama |
| Docker | containers, volumes |
| Git | worktrees of the project |
| Processes | started by the agent, or listening on a port |

## Commands

| Command | What it does |
|---|---|
| `aftermath run -- <agent>` | Run an agent, then show what it left |
| `aftermath snap` | Remember the current state before you start an agent yourself |
| `aftermath diff --patch` | Show the changes, with the changed lines |
| `aftermath check` | For agents and scripts: 0 is clean, 1 is leftovers, 2 is could not check |
| `aftermath undo` | Restore files, asking about each one |
| `aftermath list` | List saved sessions |
| `aftermath remove-hooks` | Turn the automatic checks off |

## Safety

- `undo` never deletes: the current version of a file goes to a trash folder.
- It never removes packages or stops processes. It prints the command, and you decide.
- Files that look secret are never stored.
- Everything stays on your computer, in `~/.local/state/aftermath`.

## Limits

- It checks the places above, not the whole disk, and it does not prevent changes.
- Changes made by you or other programs at the same time also show up.
- Folders named `vendor`, `node_modules`, `cache` or `logs` are left out.
- Only the usual folders of version managers and downloads are checked, not those moved by a setting.
- Files that look secret, are over 1 MB or are behind a linked folder cannot be restored.
- A program that renames itself, such as the server of Next.js, is listed as "not known who started it"
  on macOS, or missed if it has no port.
- Some processes without a port are missed: macOS hides who started its own programs, such as
  `sleep`, and most agents do not pass the mark of `aftermath` on to them. For these, use
  `aftermath run -- <agent>`, with Codex as `aftermath run -- codex --no-daemon`.

## Contributing

Did an agent leave something that `aftermath` missed? Open an issue, or add it yourself: see
[CONTRIBUTING.md](CONTRIBUTING.md). Small first pull requests are welcome.

## License

[MIT](LICENSE)
