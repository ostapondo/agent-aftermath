# agent-aftermath

`git status` for your computer after an AI coding agent: see what it left behind outside the project, and undo it.

```console
$ aftermath run -- claude
autostart
  +  ~/Library/LaunchAgents/com.example.sync.plist
files
  ~  ~/.zshrc
npm
  +  eslint 9.1.0
```

It watches shell and tool settings, LaunchAgents, systemd user units and cron, packages from Homebrew,
npm, pnpm, uv, pipx and Cargo, Docker containers and volumes, git worktrees of the project, and processes
that the agent started or that listen on a port.

## Install

Works on Linux and macOS; Windows is planned. Needs [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/ostapondo/agent-aftermath
```

## Let agents check themselves

**Claude Code and Codex** do it automatically after `aftermath install-hooks`. When a task is done, the
agent is asked once to clean up or explain what it left. Codex runs the hooks only after you approve them:
type `/hooks` there. `aftermath remove-hooks` turns this off.

**Any other agent**: start it with `aftermath run -- <agent>` and add this to its `AGENTS.md`:

```markdown
Before you say you are done, run `aftermath check`.
Exit code 1 means you left something behind: clean it up or explain why it stays.
```

## Commands

| Command | What it does |
|---|---|
| `aftermath run -- <agent>` | Run an agent and show what it left behind |
| `aftermath snap` | Remember the current state, if you start the agent yourself |
| `aftermath check` | Exit with 0 if clean, 1 if not, 2 if something could not be checked |
| `aftermath diff --patch` | Show the changes, with the changed lines |
| `aftermath undo` | Restore files, asking about each one |
| `aftermath list` | List saved sessions |

## Good to know

- `undo` restores only files, and never those behind a linked folder. For the rest it prints the command to run.
- Files that look secret are never stored, so they cannot be restored.
- Changes made by you or other programs at the same time also show up.
- It reports changes; it does not prevent them.
- Codex does not mark what it starts. To find also processes without a port, start it with
  `aftermath run -- codex --no-daemon`.
- macOS hides who started its own programs, such as `sleep`, so they are found only if they listen on a port.
- Everything stays on your computer, in `~/.local/state/aftermath`.

## Contributing

Did an agent leave something that `aftermath` missed? Open an issue, or add it yourself: a package
manager is one entry in `aftermath/collectors/packages.py` plus a test.
See [CONTRIBUTING.md](CONTRIBUTING.md). Small first pull requests are welcome.

## License

[MIT](LICENSE)
