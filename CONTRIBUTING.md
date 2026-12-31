# Contributing & Versioning

## Versioning — Semantic Versioning 2.0.0

The version is `MAJOR.MINOR.PATCH`. It is stored in the [`VERSION`](VERSION) file, which is the single source of truth.

| Bump | When |
|---|---|
| **MAJOR** | Breaking change to config format, CLI or public behaviour |
| **MINOR** | New feature, backwards compatible |
| **PATCH** | Bug fix, docs or internal change only |

- While the project is `0.y.z` it is pre-stable, and a MINOR bump may contain breaking changes.
- Pre-releases use a suffix: `0.2.0-alpha.1`, `0.2.0-rc.1`.
- Planned mapping to the HLD phases: P0 spikes → `0.1.x`, P1 → `0.2.0`, P2 → `0.3.0`, first stable → `1.0.0`.

## Commit messages — Conventional Commits 1.0.0

```
<type>(<optional scope>): <short summary in imperative mood>

<optional body: what and why>

<optional footer: BREAKING CHANGE: ..., Refs: #12>
```

Allowed types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`.
Suggested scopes: `ui`, `core`, `agent`, `policy`, `models`, `audio`, `capture`, `input`, `platform`, `config`, `phone`.

Examples:
```
feat(audio): add push-to-talk recording via PipeWire
fix(input): map coordinates using the stream logical size
docs(hld): record gemma4 combined audio+image test
feat(config)!: rename [agent] section to [loop]
```

- `feat` → MINOR bump, `fix`/`perf` → PATCH, `!` or `BREAKING CHANGE:` → MAJOR (MINOR while `0.y.z`).
- The `commit-msg` hook in `.githooks/` rejects messages that don't match. Enable it once per clone:

```bash
git config core.hooksPath .githooks
```

## Branches

| Branch | Purpose |
|---|---|
| `main` | Always working; every commit here is releasable |
| `feat/<short-name>` | New feature |
| `fix/<short-name>` | Bug fix |
| `docs/<short-name>` | Documentation |
| `spike/<short-name>` | Throwaway experiment (HLD phase P0); never merged as is |

Work on a branch and merge into `main` with a pull request (or `git merge --no-ff` locally).

## Releasing

1. Move the `[Unreleased]` entries in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD` heading and update the compare links.
2. Write the new version into `VERSION`.
3. Commit: `chore(release): vX.Y.Z`
4. Tag it with an annotated tag:

```bash
git tag -a vX.Y.Z -m "vX.Y.Z"
```
