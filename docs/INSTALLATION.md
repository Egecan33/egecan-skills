# Installation

Pick the smallest option that covers what you need. They can be combined.

| Option | Always in context | Best for |
| --- | --- | --- |
| Working agreement only | one `AGENTS.md` block | any project, any agent |
| Router mode | one skill description | access to the whole catalog at the lowest standing cost |
| Packs | the descriptions of the packs you choose | work you do every day |

The current sizes are in the README's budget table.

## 1. Working agreement

Append the block to your project's `AGENTS.md`:

```sh
curl -fsSL https://raw.githubusercontent.com/Egecan33/egecan-skills/main/essentials/AGENTS.md >> AGENTS.md
```

From a checkout, `python3 scripts/install.py core --project <your-project> --apply` does the same and will not add it twice. If your Claude Code version does not read `AGENTS.md`, add a `CLAUDE.md` containing the single line `@AGENTS.md`.

## 2. Router mode

```sh
git clone https://github.com/Egecan33/egecan-skills ~/.egecan-skills
python3 ~/.egecan-skills/scripts/install.py router --apply
```

This links `skill-router` into `~/.claude/skills/`. Add `--host codex` for `~/.agents/skills/`, `--project <folder>` to install into that project's own skills folder instead of your home folder, or `--dest <folder>` for any other location. The router finds the rest of the catalog through the link, and `git pull` in the checkout updates everything.

## 3. Packs

```sh
python3 ~/.egecan-skills/scripts/install.py pack rag ops --apply
python3 ~/.egecan-skills/scripts/install.py all --apply --host codex
```

Pack names: `essentials`, `rag`, `ops`, `web`, `evidence`, `studio`. Without `--apply` the command prints its plan and changes nothing. A destination that already exists is skipped, never overwritten. `--copy` makes standalone copies instead of links.

### Claude Code plugins

The repository is also a plugin marketplace with one plugin per pack:

```text
/plugin install essentials --marketplace Egecan33/egecan-skills
/plugin install rag --marketplace Egecan33/egecan-skills
/plugin install ops --marketplace Egecan33/egecan-skills
/plugin install evidence --marketplace Egecan33/egecan-skills
/plugin install router --marketplace Egecan33/egecan-skills
```

If your version does not accept `--marketplace`, add the marketplace first:

```text
/plugin marketplace add Egecan33/egecan-skills
/plugin install rag@egecan-skills
```

The manifest passes `claude plugin validate`. See the validation record for what was and was not exercised.

### Other installers

The layout is the conventional `skills/<name>/SKILL.md`, which is what `npx skills add Egecan33/egecan-skills` and similar tools look for. That path has not been tested from this repository.

### By hand

Copy a whole skill folder, with its `references/`, `scripts/` and `assets/`, into the host's skills folder:

| Host | Project | Personal | Explicit use |
| --- | --- | --- | --- |
| Claude Code | `.claude/skills/<name>/` | `~/.claude/skills/<name>/` | `/skill-name` |
| Codex | `.agents/skills/<name>/` | `~/.agents/skills/<name>/` | `$skill-name` |

Host locations were checked against the hosts' documentation on 2026-10-16: [Claude Code skills](https://code.claude.com/docs/en/skills), [OpenAI Build skills](https://learn.chatgpt.com/docs/build-skills).

## Uninstall

Remove the link or folder you installed from the host's skills folder, and delete the block between `essentials:start` and `essentials:end` from `AGENTS.md`. Nothing else was changed.

## What the scripts need

Python 3.10 or newer, standard library only. Nothing is installed, nothing is downloaded. The upstream tools named by the evidence pack (pgTAP, Schemathesis and so on) are needed only if you run those tools for real; see [compatibility](COMPATIBILITY.md).
