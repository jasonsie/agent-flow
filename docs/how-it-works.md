# How it works

This repository is the single source of the owner's global AI CLI setup. You edit
sources here; scripts apply them to each CLI's native folders; a healthcheck reads the
live state back. Earlier decision records (ADRs and finished plans) are in git history:
`git show 3507344:docs/adr/`.

## Layout

```text
config/              the sources the installers apply
  ai-clis.json         which CLIs are on, and where each one reads things
  global-agents.md     the rules every CLI loads in every project
  cli-settings.json    per-CLI `enforce` and `default` settings keys
  mcp-servers.json     MCP servers shared by the CLIs
  plugins.json         the plugin list: each plugin's GitHub source, pin and target CLIs
  upstream-docs.json   the documentation sources mirrored into docs/upstream/
  cloud.json           the skills cloud sessions leave out, each with the reason
skills/              shared skills; skills.lock pins adapted ones; worktree-guard/ holds its hook,
                     declared in its feature.json; git/ a bundle: the git step
                     skills and approve; web-teardown/ the web-teardown command,
                     its pinned tool list and a reference per question
features/            a folder per feature, moved here one at a time: its code, tests, skill
                     and feature.json together; small-commits/ and herdr-title/ are the first two
lib/                 features.py (each feature's feature.json, found by its folder) and door.py
                     (`ai-dotfiles hook`: one call per event runs every feature that wants it)
  install/             installer.py (shared by every step), steps.py (the one ordered list of steps),
                       run.py (install, uninstall, check and help over that list) and one file per step
scripts/             ai-dotfiles, install.sh, uninstall.sh, healthcheck.sh (entry points);
                     agent_hooks.py (the CLIs' hook formats behind one interface);
                     agent_hooks.ts (Pi's extension);
                     statusline.py (the status line Claude Code and Antigravity run) and
                     statusline.ts (Pi's footer, the same lines drawn natively);
                     cloud_session.py (what a cloud session on this repo gets at start)
  cloud/               environment.sh (a cloud environment's setup script) and setup.sh (what it runs)
  upstream/            the weekly docs sync and its pull request report
  tests/               unit tests for all of the above
docs/
  how-it-works.md      this file
  agents/              the engineering skills' setup: issue tracker, triage labels, domain docs
  upstream/            machine-written mirrors of upstream docs, their indexes, and the skill catalogs
.claude/settings.json  the hooks a cloud session on this repo runs; see Cloud sessions
```

## The flow

```text
YOU EDIT                          APPLIED BY lib/install/ (ai-dotfiles = install.sh)   LANDS IN
config/ai-clis.json           ─►  every step: which CLIs, and their paths  ─►  (the CLIs switched on)
config/global-agents.md       ─►  instructions.py (symlinks)               ─►  each CLI's global instruction file
config/cli-settings.json      ─►  settings.py (merges listed keys)         ─►  settings.json / config.toml
scripts/statusline.py         ─►  settings.py (the statusLine keys run it) ─►  Claude Code's and Antigravity's status line
scripts/statusline.ts         ─►  skills.py (links it as an extension)     ─►  Pi's footer
config/mcp-servers.json       ─►  mcp.py (native `mcp add`, or a merge)    ─►  Claude Code, Codex, Pi, Antigravity
config/plugins.json           ─►  plugins.py (each CLI's plugin manager)   ─►  each CLI's plugin store; ~/.local/bin/<command>
skills/<name>/                ─►  skills.py (links)                        ─►  every CLI's skill folder
scripts/ai-dotfiles           ─►  skills.py (link)                         ─►  ~/.local/bin
skills/web-teardown/scripts/ ─►  skills.py (link)                         ─►  ~/.local/bin/web-teardown
skills/*/feature.json         ─►  hooks.py (one door entry per event)      ─►  each CLI's hook file: ai-dotfiles hook
features/herdr-title/         ─►  herdr_title.py (labels.json, each call)  ─►  the label on the agent's row in Herdr
scripts/agent_hooks.ts        ─►  skills.py (link)                         ─►  Pi's extension folder; it calls the door
                                  installer.py: reads ai-clis.json; the safe writes every step shares
                                  scripts/healthcheck.sh checks the live state

WEEKLY  config/upstream-docs.json ─► scripts/upstream/sync-upstream.py ─► docs/upstream/ on branch upstream-sync ─► review PR
```

`install.sh` writes by default; `--dry-run` previews; `--target=<cli>` limits a run to one
CLI listed in `config/ai-clis.json`. Each step is idempotent: a second run reports 0
changes. `ai-dotfiles` (linked on the first run) wraps the entry points from any folder:
`install`, `update` (fast-forward pull of `main` on a clean tree, then install),
`uninstall`, `check`.

Run in a linked worktree (`.claude/worktrees/<name>`, which `ship-pr` deletes), the steps read
what they install from the worktree but name the main checkout in every link
(`installer.live_root()`); hook entries name no checkout, since each runs the door. So
`--dry-run` there previews what installing will change once the work merges, and the
healthcheck measures this Mac against the main checkout; its tests and portability check stay
the worktree's. Something the work adds, such as a new skill, is linked
before the main checkout has it, so install for real from the main checkout after the merge.

## Which CLIs: config/ai-clis.json

Each entry names a CLI, switches it `on` or off, and says where it reads its global
instructions, settings, MCP servers, skills and, where it has them, hooks (`hooks`) or
extensions (`extensions`, Pi). Paths start with `~/`. The file is checked strictly: a
missing or unknown key, an `on` that is not `true` or `false`, or a CLI the steps have no
code for stops the run.

- **The file is the desired state.** A run installs for each CLI switched on and takes out
  of each CLI switched off what this repo put there: the instruction link (the original
  comes back), skill links, hook entries and Pi's extension. Settings keys and MCP servers
  stay, as with any uninstall.
  A CLI switched off gets no folders created.
- **A shared folder stays while any CLI that is on reads it** (`~/.agents/skills`, for
  Codex and Pi).
- **`--target` only narrows a run** to one CLI; `all` means every CLI in the file, on or
  off. `uninstall` removes for every selected CLI whatever its switch.
- **How each CLI's files are edited stays in code:** Codex settings are TOML, each CLI
  has its own `mcp add`, hook events differ, and Pi takes an extension.

`uninstall.sh` runs each step's `--uninstall` in reverse order and removes whatever points
into this repo: instruction links (restoring the file from before the first install),
skill links, hook entries, Pi's extension, the command links, and a settings key whose value
runs this repo's command (the status line). The other settings keys and the MCP servers stay
and are listed, because they hold no repo paths and could be the user's own. After it,
deleting the repo breaks nothing.

## Where each CLI reads things

| | Claude Code | Codex CLI | Pi | Antigravity (CLI and IDE) |
|---|---|---|---|---|
| Global instructions | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `~/.pi/agent/AGENTS.md` | `~/.gemini/GEMINI.md` |
| Project instructions | `CLAUDE.md`; `AGENTS.md` when no `CLAUDE.md` exists | `AGENTS.md` | `AGENTS.md`, else `CLAUDE.md` | `AGENTS.md`, `GEMINI.md` |
| User skills | `~/.claude/skills` | `~/.agents/skills` | `~/.agents/skills`, `~/.pi/agent/skills` | `~/.gemini/config/skills` |
| Settings file | `~/.claude/settings.json` | `~/.codex/config.toml` | `~/.pi/agent/settings.json` | `~/.gemini/antigravity-cli/settings.json` |
| MCP servers | `~/.claude.json` via `claude mcp add` | `config.toml` via `codex mcp add` | `~/.pi/agent/mcp.json` via `pi mcp add` | `~/.gemini/config/mcp_config.json`, merged (no `mcp add`) |
| Hooks | `~/.claude/settings.json` (`hooks`) | `~/.codex/hooks.json`, run after approval in `/hooks` | none; `~/.pi/agent/extensions/*.ts` | `~/.gemini/config/hooks.json` |
| Status line | `statusLine` in `settings.json` runs `ai-dotfiles statusline` | `tui.status_line` in `config.toml`: Codex's own items | `~/.pi/agent/extensions/ai-dotfiles-statusline.ts` replaces the footer, drawing the same lines | `statusLine` in `settings.json` runs the same script |
| MCP server guidance | server instructions | server instructions | only the `description` in `mcp-servers.json` | not documented |
| Explicit-only skill | `disable-model-invocation: true` | `agents/openai.yaml`: `policy.allow_implicit_invocation: false` | `disable-model-invocation: true` | none documented; may load implicitly |

The installers read the paths in the first six rows from `config/ai-clis.json`. To move
a CLI's folder, edit its paths there; `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and
`PI_CODING_AGENT_DIR` are never read for paths, and a run warns when one is set and
disagrees with the file.

Checked at runtime on 2026-10-16 and 2026-10-17: every CLI loads the global file and a
project `AGENTS.md`, and lists the `grilling` skill. Codex can be checked
without a model call: `codex debug prompt-input "hi"` prints what it would send.

## Plugins: config/plugins.json

A plugin is an installable bundle (skills, commands, agents, hooks, MCP servers, commands
for PATH) kept in its own GitHub repo. `config/plugins.json` lists the ones every Mac gets,
the way `package.json` lists dependencies; npm's `install` and `uninstall` are the model,
nothing more. Each entry names a plugin (its key is the manifest's `name`), its GitHub
`source` (a repo whose root is the plugin), an exact `version` (the pin) and the `targets`
it goes to. The plugins step installs the pin's release tag, `<name>--v<version>`, through
each CLI's own plugin manager, and reads the CLI back afterwards: a CLI can report success
and keep the old version.

| | Claude Code | Codex CLI | Pi | Antigravity |
|---|---|---|---|---|
| Install | `plugin marketplace add <repo>#<tag>`, then `plugin install` | `plugin marketplace add <repo> --ref <tag>`, then `plugin add` | `pi install git:github.com/<repo>@<tag>` | `agy plugin install <repo URL>/tree/<tag>` |
| Move to a new pin | set the ref in `extraKnownMarketplaces`, `marketplace add` again, `plugin update` | set `ref` under `[marketplaces.<name>]`, `plugin marketplace upgrade` | `pi install` at the new tag | `agy plugin install` at the new tag |
| Remove | `plugin uninstall`; the marketplace too when nothing else uses it | `plugin remove` | `pi remove` | `agy plugin uninstall` |
| Read back | `plugin list --json` | `plugin list --json` | `settings.json` (`packages`) | `plugin list --json` |
| Plugin `bin/` on PATH | yes, after the user's own entries | no | no | no |

Rules the step follows:

- **Before any change:** every tag it needs exists on GitHub (a missing one stops the run
  and prints `claude plugin tag --push`), and each plugin's manifest at its tag agrees with
  the list: named as its key, every dependency it declares listed, aimed at the same CLIs,
  pinned inside its range (`^`, `~`, exact, `>=`). Dependencies are listed with their own
  pin, like strict peer dependencies; nothing is resolved.
- **Only ai-dotfiles moves versions.** Claude's managed marketplaces get `autoUpdate: false`;
  Claude's own auto-update would otherwise move a dependency past its pin.
- **Commands on PATH, like an npm global install.** For a plugin whose `bin/` holds
  executables, one checkout at the tag lives in `~/.local/share/ai-dotfiles/plugins/<name>`
  and each command is linked into `~/.local/bin`, so it runs the same in every CLI and the
  shell. A name there that is not absent or our link stops the run. An unchanged pin is
  checked offline (`git describe` in the checkout).
- **The list controls only what it names.** Dropping a plugin, or a CLI from its targets,
  removes it there on the next install, only where the receipt says the step installed it.
  A plugin a CLI already had when first listed is taken over: moved to its pin, recorded as
  such, never removed. A CLI switched off, and `ai-dotfiles uninstall`, leave plugins, links
  and checkouts in place and list them, like MCP servers.
- **A plugin the user disabled stays disabled;** the step never runs a command that would
  re-enable it.
- **Gaps are the plugin's job.** ai-dotfiles distributes; it never adapts content. A feature a
  CLI cannot load as shipped is filled with that CLI's own feature where one exists (commands
  as skills, Antigravity's own `hooks.json` and `mcp_config.json`, a Pi extension for hooks
  and MCP), else documented. The rules, with the facts behind them and the trial-install
  commands, are the `portable-plugin` skill. Every plugin in `config/plugins.json` goes to all
  four CLIs.
- **Matt Pocock's skills are a plugin.** The adapted copies (`grilling`, `tdd`, `to-spec` and
  the rest) live in the owner's fork, sieener/skill, released as `mattpocock-skills`; this repo
  keeps only `which-skill`, which routes to them by bare name. Claude Code and Codex list them
  as `mattpocock-skills:<skill>`.

Adding, bumping or removing a plugin is a hand edit of `config/plugins.json`, applied by
`ai-dotfiles install`; a release in a plugin repo ends by bumping its pin here. `ai-dotfiles
check` needs nothing plugin-specific: the step is idempotent, so a missing plugin, a wrong
version or a plugin to remove shows up as a pending change.

## Principles

- **Shared behavior, native differences.** The same intent reaches each CLI through its
  native surface. A missing capability is documented, never shimmed. The shell is the one
  surface all four CLIs share, so `web-teardown` drives its own pinned browser from there; the
  CLIs' built-in browsers are neither used nor emulated.
- **Link what is read-only; merge what a CLI writes.** Instruction files and skills are
  symlinks to one source. Settings files are never linked, because each CLI writes its
  own state into them; only listed keys are merged.
- **Global only what applies everywhere.** The global agents file
  (`config/global-agents.md`) is loaded into every session of every project, so it holds
  only rules true in every repository and every CLI. Everything else lives in a project's
  `AGENTS.md` or in a skill, which loads on demand.
- **Never write through a link.** A CLI's memory or rule-saving feature must not edit the
  shared file; `~/.gemini/config/AGENTS.md`, where Antigravity appends rules, is never linked.
  The one deliberate exception is the `house-style` skill, which writes its `STYLE.md` and
  `templates/` in this repo on a branch: live in every CLI at once through the links; the
  merge keeps them.
- **Portable across Macs.** No usernames, checkout paths, or Homebrew prefixes in `config/`
  or `scripts/`; scripts resolve their own location. The healthcheck enforces this.
- **Safe by default.** `--dry-run` previews, idempotent, back up before writing,
  refuse to overwrite anything a script did not create, and roll back on failure. Every
  step writes through `apply()` in `lib/install/installer.py`, so these rules live in
  one place.

## Settings: enforce and default

`config/cli-settings.json` (version 2) lists, per CLI, an `enforce` group and a `default`
group. `enforce` holds the settings this repo owns (approval policy, sandbox, the status
line) and is put back on every install. `default` holds values the CLI writes back itself
and is written only while a CLI has no value: model choices, and Claude Code's
`skip*PermissionPrompt` keys, which record that you accepted the bypass or auto-mode dialog.
A model you pick in a CLI's own menu, or a dialog you accept, stays, and the preview and
healthcheck report it as a "local choice kept". Enforcing such a key never settles: the
install undoes the CLI's write, and the CLI writes it again. A key is a dotted path;
for Codex's TOML, a top-level key or `table.key`.

## Memory

- **Across sessions:** the `handoff` skill writes the session's state to a temporary file
  that another session or CLI picks up; nothing in a repository tracks tasks.
- **Project memory:** the project's `AGENTS.md`, read natively by every CLI. When a
  project also has a `CLAUDE.md`, it links to `AGENTS.md` or imports it with `@AGENTS.md`.
- **Claude's auto memory** stays on as a per-machine, Claude-only scratchpad.

## Daily log

The daily logger is a work journal under `~/Developer/mine/tools/daily_logger`. It belongs
to the [daily-log plugin](https://github.com/jasonsie/daily-log-plugin): its grammar, the
`daily-log` command that writes it, the 04:00 day pass, and `agent_sessions`, which reads each
CLI's session transcripts. This repo pins the plugin in `config/plugins.json`. The plugins step
installs it in each CLI and links `daily-log` into `~/.local/bin`. The plugin schedules its own
pass with `daily-log schedule`.

- **herdr-title reads transcripts through the plugin.** It loads `agent_sessions` from the
  plugin's checkout, `~/.local/share/ai-dotfiles/plugins/daily-log` (`plugins.SHARE`). Without
  that checkout it works with less: the model gets no last reply, a usage-limit note goes
  unseen, and the hook's own message is all it reads.
- **The old pass goes.** Until December 2026 this repo scheduled the pass itself, as
  `com.ai-dotfiles.daily-log-day`. `lib/install/launchd.py` now only boots that job out and
  removes its plist, found by its marker; `daily-log schedule` refuses while it is there. Before
  November 2026 a Stop hook nudged every session that edited files; `hooks.py` takes its
  entries and state folder out when it finds them.

## Web teardown

`web-teardown` (`skills/web-teardown/scripts/web_teardown.py`, linked into `~/.local/bin`; Python
3.11, standard library only) takes a running site apart and writes a report on how it is built.
It is the one surface the skill and its tests use, so all four CLIs run the same steps. The skill
(`skills/web-teardown/SKILL.md`) says when each command runs; `references/report.md` holds the
report's contract, a reference per question holds that question's signals and deep-dive recipe,
and a playbook per product type (`references/playbooks/`) holds that type's textbook design. A
**run** is one teardown of one site.

```text
tools check|install   the pinned tools; install lists the download and waits for the owner's OK
(opening question)    report folder, pages, focus, journeys, sign-in, extra checks, crawl budget;
                      nothing touches the site before the answer; no answer takes the defaults
start <url>           sweep; the run's private folder and notes (--focus kept there and in the
                      evidence's run block); one run in progress at a time
capture               per named page: first load, second load, the HTML the server sent (the
                      JavaScript-off view), cookies and storage, page speed, accessibility audit,
                      the React tree when React is found
journey, step         a journey the agent walks with the owner: each step's requests and the
                      change in the page
checks, crawl         the extra checks, refused in code unless the run started with them on
analyze               numbered, redacted evidence (E1…) for the thirteen questions, per-template
                      artifacts (anatomy/), openapi.yaml, and the design draft (design/)
inspect …             read-only, short views of a run: anatomy, timeline, why, code, diff, a11y,
                      design
source add <url>      a published source the report cites: fetched, its title, date and retrieval
                      time kept in the run under a D-number
(report)              the agent writes report.md, a system-design write-up in reverse; each claim
                      observed (an E-number), inferred (says from what) or documented (a D-number)
end                   close the browser; delete its profile and socket link
```

```text
~/.local/state/web-teardown/          private root, owner-only, never synced
  runs/<host>-<YYYY-MM-DD>/             one per run: capture, browser profile, run notes, the
                                        design draft as JSON (design/), cited sources (sources.json)
  index.json                            each run's report folder
~/.local/share/web-teardown/tools/    the pins in skills/web-teardown/scripts/pins.json: agent-browser,
                                      wakaru, har-to-openapi, Chrome for Testing, the fingerprints
<report folder>                       chosen per run; default ./web-teardown/<host>/<YYYY-MM-DD>/:
                                      report.md, evidence.md, anatomy/, design/, openapi.yaml
```

- **The report runs the RADIO framework in reverse.** RADIO (Requirements, Architecture, Data
  model, Interface, Optimizations) is how front-end system-design write-ups such as
  GreatFrontEnd's "Pinterest" go from a brief to a design; a teardown goes from the running site
  back to the requirements and decisions that explain it. Ten parts: product and scope,
  requirements, defining constraints, key decisions, architecture, data model, interface, four
  to six deep dives, summary, references; an appendix keeps a verdict line per question. The
  thirteen questions are the evidence base and the catalog of deep dives, no longer the report's
  sections.
- **Three bases for a claim.** Observed (the evidence shows it), inferred (reasoned, with its
  basis) and documented (a source the site's makers published: an engineering post, a talk, a
  repository, public docs; numbered D1, D2 …). An observation outranks a source; a clash becomes
  an open point. The agent searches by public names only and sends no value from the run.
- **Citations come from the run.** `source add` fetches the page itself, without the browser; a
  failed fetch records nothing. It refuses the hosts of the run's own addresses, redirects to them
  included, and the skill's writer brief forbids fetching the site under study, for the writer and
  every subagent below it. The brief is an instruction: nothing in code stops another fetch tool.
- **The design draft is a draft.** `analyze` drafts, from the evidence and the pages: features
  (what a user can do), components (each template's parts, server-sent or not), entities (the
  data the site moves, names and types only) and a product-type ranking from weighted markers
  (`teardown/design/product.py`). Every row cites evidence ids or an anchor; the agent confirms
  or corrects each row in the report, and `inspect design` reads it.
- **Playbooks are guidance, not evidence.** One per product type (content, feed, editor,
  commerce, dashboard, chat, media, booking, search): its signals (the draft's marker ids), its
  defining constraints, its decisions with the capture markers that tell each option apart, the
  architecture to expect, its deep dives ranked with recipes for the ones the questions lack, and
  where its makers publish. The report cites a playbook as the textbook option, never as what the
  site does. The focus (`start --focus`) puts its deep dive first.
- **A run observes.** It sees what a normal visit loads and the journeys the owner walks, plus
  public discovery files (robots.txt, sitemap.xml, `/.well-known/*`, served source maps). It never
  gets around a login, hides that the browser is automated or solves a CAPTCHA. There is no domain
  allowlist: it would hide the CDNs, APIs and sign-in providers a run has to observe. A claim the
  run cannot observe is marked inferred.
- **The owner signs in; the agent watches.** For signed-in areas a visible browser opens with a
  fresh profile used for that site only, and records while the owner signs in, so the sign-in
  flow is evidence. The agent never types or reads a password; password-like form fields are
  scrubbed from the raw traffic right after recording stops, and the profile is deleted at `end`.
- **The extra checks are gated in code.** One GraphQL schema request per endpoint the capture
  saw, the common API-doc addresses, and a crawl of one page per kind of address within a
  budget (50 by default). `checks` and `crawl` refuse unless `start --extra-checks` was given,
  which the owner does by saying yes at the opening question; a passing question or a run nobody
  answers never probes a site. **The owner accepted the risk:** on any site, the crawl reads
  robots.txt without obeying it and takes no pauses, so it may breach the site's terms, trip rate
  limits or get the owner's address blocked. A refused schema request is recorded, never worked
  around.
- **Redaction applies to everything that leaves the private folder.** Credential-like headers,
  cookie values, query parameters (also compound names and JSON-valued ones, such as GraphQL
  variables) and JWT signatures are replaced; response bodies shrink to their shape (key paths and
  types); `openapi.yaml` is built from stand-ins of each value's type, with no examples.
- **Private data is kept briefly.** A run's raw capture stays 14 days, for follow-up questions
  and a newer analyzer. Every `start` sweeps away older runs and the browser left by a run that
  did not end. `web-teardown wipe [<host>]` (a host takes its `www.` and port variants) lists what
  it would delete and deletes only with `--yes`, after the owner's OK; it never deletes a report
  folder (they may sit in a repo or the vault), lists the ones it knows, and says the CLIs' own
  transcripts are beyond its reach.
  Recovered code (`unpack`, wakaru) stays in the private folder; the report quotes only short
  snippets with file and line.
- **Every browser call goes through `web-teardown ab`:** the pinned binary, the profile, sockets,
  downloads and screenshots redirected into the run's folder, Chrome's crash reporter off, and
  page content marked untrusted (`--content-boundaries`). The shell's own `AGENT_BROWSER_*`
  variables and agent-browser's config files are left out. `ab` refuses the flags that would hide
  the automation (`--user-agent`, a `User-Agent` among extra headers, `--init-script`,
  `--extension`); `doctor --fix`, which reinstalls Chrome and purges state; and the flags and
  subcommands that would leave the run: another browser or engine, another profile, session or
  provider, state saved or loaded outside the run, other folders for its files, and a file to write
  that is not named by an absolute path in the run's folder, or a stop or save that names none
  (`teardown/ab_guard.py`; checked again when the pin moves). The socket folder is reached through
  a short link in the temp folder (agent-browser refuses a long socket path); `end` and wipe delete
  it. A test captures a fixture site, wipes, then searches the private root, `~/.agent-browser/`
  and the temp folders for its host.
- **Tools are pinned and installed on first use.** agent-browser is 0.x: moving its pin repeats
  the checks of the spike (#145) and the no-trace test. A changed pin reinstalls on the next run.
  webappanalyzer's fingerprints (GPL-3.0) are downloaded at a pinned commit and never committed,
  so this repo's MIT license needs no notices row.
- **Not a cloud skill.** `config/cloud.json` leaves it out: it needs a local browser and an open
  network, and the cloud's Trusted network level refuses most hosts.
- **The design record** (decisions R1 to R20, with the options rejected) and the tool research are
  in git history: `git log --diff-filter=D -- docs/plans/web-teardown.md`, the commit before the
  deletion. Spec: jasonsie/ai-dotfiles#143.

## Status line

One script, `scripts/statusline.py`, draws the status line in Claude Code and Antigravity: each
runs `ai-dotfiles statusline` (the `statusLine` key `cli-settings.json` enforces) with the
session as JSON on stdin and shows what it prints. Pi runs no command for its footer: an
extension, `scripts/statusline.ts`, replaces it and draws the same lines natively, in Pi's
theme colours. Each payload, and Pi's session, is turned into one set of facts; the golden cases
in `scripts/tests/statusline_cases.json` (facts in, lines out) are passed by both renderers, so a
change to the look fails the other's tests until it matches.

```text
📁 ~/repo  🌿 main ⎇ agent-2  🤖 Fable 5.1 · max · ⚡fast  📟 v2.1.318
🧠 Context: 93% [=========-]
⏳ 23% → 14:00  41% → Thu 08:00  💰 $0.12
```

- **Line 1:** the folder; the branch, with the worktree's name when the session works in a
  linked one and the folder does not already end in it (`⎇ fix-x` shows from a subfolder only); the model with its effort, `thinking off` and `⚡fast` only when so; the CLI's
  version. While a session has a worktree of worktree-guard's the work name
  (`🌿 fix/prune-worktrees`) replaces the branch: Claude Code reads it from the record beside
  the worktree its folder is in, Antigravity (its folder stays the main checkout) from the
  guard's record of the session, found by the payload's `session_id`. Once the worktree is
  gone the branch shows again.
- **Line 2:** the context left, from the CLI's own percentage, `?` before the first reply.
  **Line 3:** the rate-limit windows (Claude: the 5-hour then the 7-day window, with no label, and
  the spend limit as `spend`; Antigravity: its quota buckets by name) and the cost, each when the
  CLI sends it; no line when it sends neither. A window shows the share
  used and the local time it resets, with the weekday when that is not today; a window whose
  reset has passed is left out. The figures are those of the session's last API response: the
  CLI re-runs the script on changes in the session and at each reset time, not on a clock, so
  they can lag what other sessions have spent since.
- **Codex** runs no script: `tui.status_line` lists its own items (`current-dir`, `git-branch`,
  `model-with-reasoning`, `codex-version`, `context-remaining`, `five-hour-limit`,
  `weekly-limit`) and cannot follow a steered session, so its footer keeps showing the main checkout: **a gap, not emulated**. Instead
  worktree-guard answers the session's next tool call after a worktree is made or deleted with
  a one-line notice (a `systemMessage`, Codex's own channel for a line to the person: native, not a
  shim): `fix/x works in <path>`, then `fix/x is deleted; the
  session is back in <repo>`. The notice comes with the next call, not the moment the worktree
  changes, so a deletion by `ship-pr` is told only if the session makes another call.
  The two limit items are the share left of the account's primary and secondary usage limit,
  each omitted when there is none (a free plan has one 30-day window, shown by the first); they
  fill in behind a gateway too, since Codex reads them from its own responses.
  **Pi**'s footer is ours (`scripts/statusline.ts`): line 1 shows the session's name after the
  folder, the model's name, the provider its id names (`agy-cli`), the thinking level in place
  of an effort, `→ model` for the model a virtual one sent the last request to, and Pi's version;
  other extensions' statuses get a fourth line. A narrow pane drops, in order, the version, the
  session name and the route, then shortens the folder from the left (`…/ai/ai_dotfiles`), down to
  `…` when it only repeats the work name; line 3 drops the window that resets furthest away
  first, the cost last; `…` cuts a line only when nothing else fits. The hooks extension (`scripts/agent_hooks.ts`)
  sets a footer status, `worktree`, with the work name, set and cleared by the same next-call
  answer; the footer shows it in place of the branch, as Antigravity's line does. A resumed Pi
  session shows it after its worktree next changes.
- The script never fails: bad input prints what it can and exits 0. `ai-dotfiles check` runs
  it once. An uninstall removes the two `statusLine` keys, which would otherwise run a command
  that is gone.

## Approve

When the user has reviewed an agent's branch and says "approve", the `approve` skill lands
it. The agent commits (small-commits) and writes the PR body (pr skill); then
`ai-dotfiles approve --title T --body-file F` runs the git step skills in order.

```text
skills/git/                          a bundle; the installer links each skill by its own name
  scripts/git_run.py                 the runner every step shares; tests fake git and gh here
  feature.json   the commands this bundle adds (`ai-dotfiles --help` lists them)
  push-branch/   origin gets the branch
  open-pr/       the PR, opened or reused
  approve-pr/    approval as the repo's reviewer (the reviewer command: the cache)
  archive-tag/   archive/<name> at the tip; worktree-guard imports it too
  merge-pr/      a merge commit
  prune-branch/  base pulled; branch deleted here and on origin; then its worktree
  approve/       preflight, then the six above, in that order
  ship-pr/       an agent's finish: checks, push as <type>/<slug>, PR, worktree deleted
```

- **Steps:** preflight (a branch other than the base, no tracked changes), then the six.
  Each is skipped when done, so a stopped run is rerun as is; nothing is undone on failure.
  Each step's skill holds the fix for its own stops.
- **By number:** `ai-dotfiles approve <n>` lands PR n from any session, with no local branch or
  worktree: reviewer approval, archive tag at the PR head, merge commit, remote branch deleted,
  then the main checkout fast-forwarded only when git can without touching uncommitted files
  (never a stash or reset; otherwise skipped, with the reason). Each step is skipped when done.
  Run in PR n's own linked worktree, it ends that worktree too, as below.
- **The end:** run in the linked worktree that holds the work, either form leaves only the
  archive tag: the branch deleted, the main checkout fast-forwarded, then the worktree deleted,
  last (nothing can run in its folder after it), through worktree-guard, so its record, its
  owner and the session's binding go too. It is kept, as a `skipped:` line, in a repo whose
  flow is off, when the guard did not make it, while another live session owns it, or while it
  holds uncommitted files or a commit on no remote. A worktree holding other work is untouched;
  by number, so is the PR's own while it holds uncommitted files or commits the PR lacks.
- **Ship:** `ai-dotfiles ship-pr` is the agent's own finish, before the person reviews: in the worktree
  `worktree new` made (no branch) it runs the checks (the commands of the repo's `AGENTS.md`
  Verify block), pushes HEAD as `<type>/<slug>`, opens the PR and deletes the worktree. It stops
  with no Verify block unless `--no-checks`, and, for a worktree whose name is not
  `<type>/<slug>` (made by `claude -w` or a subagent), unless `--work <type>/<slug>` names the
  branch. In a worktree `worktree pr <n>` made it pushes to that PR's own branch, fast-forward
  only, and opens no PR. It makes no archive tag: `approve <n>` tags the PR's head.
- **Stacked:** `worktree new <type>/<slug> --on <type>/<slug>` starts from another work's pushed
  branch and records it; `ship-pr` opens the PR against it. `approve` refuses any PR whose base
  is not the default branch; after a merge it points the PRs above at the merged branch's base.
- **The reviewer:** GitHub refuses self-approval, so each repo names its own reviewer login,
  cached in `git config --local approve.reviewer`. None cached: exit 3, and the agent asks
  the user and reruns with `--reviewer LOGIN`. A login is cached only once it has a `gh auth`
  token, is not the PR's author, and can read the repo. The script never invites an account;
  `ai-dotfiles git reviewer [LOGIN | --unset]` shows, sets or clears it.
- **The record:** an annotated `archive/<branch without its first segment>` tag at the branch
  tip, pushed before the merge commit, in the one format `archive-tag` owns: the commits' date
  span, the PR title, "merged and deleted", and a `PR:` line. A name taken by another commit
  gets the date; a tag already at the tip is reused.
- **`--dry-run`** prints each change it would make; read-only commands still run. A dry run of
  `approve <n>` fetches nothing, since a fetch writes refs.

## Cloud sessions

A cloud session is Claude Code on a fresh Ubuntu VM that Anthropic runs: claude.ai/code, the
phone's Code tab, `claude --cloud`. It reads three things: the repo's clone, the cloud
environment set on claude.ai (setup script, variables, network level) and the claude.ai account
(its synced skills and connectors). Nothing `ai-dotfiles install` writes on a Mac reaches it:
`~/.claude`, `~/.claude.json` and `~/.local/bin` stay on the Mac. A cloud session on this repo
gets its setup from the committed `.claude/settings.json`:

```text
.claude/settings.json   two hooks, each run only when CLAUDE_CODE_REMOTE is true
  SessionStart          scripts/cloud_session.py start:
                          the global rules (config/global-agents.md) as context;
                          each skill linked into .claude/skills/ (relative links into skills/,
                            ignored by git), all but config/cloud.json's local_only, then
                            reloadSkills (Claude Code 2.1.152 or later);
                          scripts/ first on PATH through CLAUDE_ENV_FILE, so ai-dotfiles runs
  PreToolUse on Bash    the door (ai-dotfiles hook), which runs the cloud features: small-commits
```

- **On a Mac nothing changes.** The gate is false there, so only the user-level hooks run and
  no `.claude/skills/` is made. Links committed to the repo would list every skill again in each
  linked worktree, a folder below the main checkout; so they are made in the cloud clone only. A
  part of `start` that fails is named in the session's context. `scripts/tests/test_cloud.py`
  runs both hooks against a temporary clone.
- **Gaps, documented rather than emulated:**
  - **One repository, outside Projects:** a session with several repositories, or a thread in a
    claude.ai Project, runs none of the repo's hooks, so it gets none of the above; a Project
    thread does not read `.claude/skills/` either.
  - **GitHub:** the session's GitHub proxy refuses `gh pr` and `gh issue` (GraphQL), tag pushes,
    branch deletes and repositories the session is not on; `gh api` REST works on its own repo.
    So the git steps stay on the Mac: a cloud session pushes its `claude/…` branch, the session's
    Create PR opens the PR, and `approve <n>` lands it. The skills that use the GitHub tracker
    (to-spec, to-tickets, triage, wayfinder, implement-spec, spec-review) reach issues through
    `gh api` only.
  - **The Mac's own:** the daily log (its journal and its schedule), web-teardown (a local
    browser, an open network), Herdr, worktree-guard (a cloud session already works alone on
    its branch), Codex, Pi, Antigravity, LSP plugins, Claude in Chrome and computer use.
  - **Plugins and MCP:** a cloud session installs no plugins from its settings. They load through
    `CLAUDE_CODE_PLUGIN_DIRS`, which the environment below sets up. context7 is added to the VM's
    `~/.claude.json` there, but the Trusted network level does not allow its host.
  - **Settings:** user settings are not read. Set `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` on the
    environment, and pick `/model` and `/effort` per session (`CLAUDE_CODE_EFFORT_LEVEL` would
    override `/effort` in every session). Whether `/advisor` works in the cloud is unverified.
  - **Network:** a new environment's network level is Trusted ("Limited" in the dialog): package
    registries and GitHub. Other hosts answer `403 host_not_allowed` until the level is Custom or
    Full.
- **Every repository, through the cloud environment.** A cloud environment's setup script gives
  every session started in it the Mac's setup, whatever the repo. Paste `scripts/cloud/environment.sh`
  as the setup script of the environment the sessions use (here, Default), and set the variable the
  report's last line gives: `CLAUDE_CODE_PLUGIN_DIRS=/opt/ai-plugins/web-clipper:/opt/ai-plugins/zkfy`.
  The script clones this repo to `/opt/ai-dotfiles` and runs `scripts/cloud/setup.sh`:

  ```text
  install.sh --cloud  ~/.claude/CLAUDE.md, the settings keys, context7, the skills config/cloud.json
                      does not keep local, small-commits' hook; no plugins step, no launchd
  ai-dotfiles         linked into /usr/local/bin
  folder hook         a SessionStart hook in the VM's ~/.claude/settings.json (below)
  plugins             each one config/plugins.json gives Claude, at its release tag, in /opt/ai-plugins;
                      then the plugin's own cloud/setup.sh, with every pin as <NAME>_REF
  report              /opt/ai-dotfiles-setup.txt, ok or FAIL per step; the setup never fails a session
  ```

  - **When changes arrive.** The setup's result is cached for about a week. A change on `main`
    reaches new sessions within that week, or at once after any edit of the environment's setup
    script.
  - **What the spike settled** (jasonsie/ai-dotfiles#80):
    - a setup script clones public repos but not private ones, which is why this repo is public;
    - the session loads what the setup writes into the VM's `~/.claude`;
    - plugins load through `CLAUDE_CODE_PLUGIN_DIRS`.
  - **A session on this repo** in that environment also runs the repo's own hooks. The rules come
    twice, the commit gate runs twice with one verdict, and each skill loads once (personal over
    project).
  - **Platforms.** This amends ADR-0005 Q3 (macOS only): a cloud session's Linux VM is a second
    platform, for Claude Code alone. launchd steps aside off macOS.
- **A person's folder, through the one command** (#212, beside the installer above until #213). Set
  `AI_DOTFILES_FOLDER=<git URL>` on the environment. Each session then clones it and runs the command there:

  ```text
  SessionStart (VM's ~/.claude/settings.json)   scripts/cloud_session.py folder
    clone $AI_DOTFILES_FOLDER → /opt/ai-dotfiles-folder (used again if there)
    npx --yes /opt/ai-dotfiles                  no terminal, so nothing waits
    reply: rules.md as context, reloadSkills; or what failed, to you and to Claude
    log: /opt/ai-dotfiles-folder.log
  ```

  - **A hook, not the setup script:** the setup script does not see the environment's variables.
  - **Left out:** the skills in `config/cloud.json`'s `local_only`, a plugin's of the same name too, and each
    core feature whose skills are all in that list.
  - **Beside the old installer:** where the folder places a file or a core link (the `ai-dotfiles` command, a
    core skill) over one of its links into the checkout, the folder wins. Its door entry stays.
  - **The installer version** `config.json` names does the run, so it must be one that knows cloud runs.
  - **A failure** leaves what the cloud setup installed.
  - **No login kept:** a user name or password in an `http(s)` address is taken out of the clone's remote
    (`git remote set-url`) at every start, so the VM's `.git/config` never holds it; nothing pulls again, and a
    manual `git pull` there asks for a login. An `ssh://` user is kept, as it is a name.
  - **Unverified until a real session:** that the GitHub proxy lets a session fetch repositories it is not on
    (the folder, a `github:` source; the spike proved it for the setup script only), and that settings keys,
    MCP servers and personas placed at session start apply to that session. A private folder cannot be cloned.
- **Remote Control has no gaps:** the phone drives a session on the Mac, with every tool, while
  the Mac is awake.
- **Check a session:** paste this probe into a cloud session on this repo. On another repo, ask for
  `cat /opt/ai-dotfiles-setup.txt` and `ls ~/.claude/skills | wc -l`.

  ```text
  Cloud probe for ai-dotfiles. Push nothing. Answer as one table (item, result):
  1. echo "$CLAUDE_CODE_REMOTE"; claude --version; command -v ai-dotfiles gh python3
  2. Is "Report to me telegraphically" in your context? Is AGENTS.md?
  3. ls .claude/skills | wc -l; can you invoke grilling, which-skill and tdd? Is approve absent?
  4. Which MCP servers and plugins do you have? The advisor, Workflow and agent-team tools?
  5. gh api repos/jasonsie/ai-dotfiles -q .full_name ; gh pr list   (expect the second to 403)
  6. curl -s -o /dev/null -w '%{http_code}\n' https://context7.com https://example.com
  7. Run `git commit --allow-empty -m probe`: the small-commits hook should block it. If it
     commits, run `git reset --soft HEAD~1` and say "hook missing".
  ```

## Upstream updates

- `scripts/upstream/sync-upstream.py` mirrors every source in `config/upstream-docs.json`
  into `docs/upstream/<source>/`: each CLI's official docs (claude, codex, pi, antigravity,
  gemini, copilot)
  and GitHub-hosted style and docs-writing guides (google, facebook), the latter at
  `<source>/<repo>/<path>`, HTML and reStructuredText converted by pandoc. Each source has a
  floor (a GitHub source: every listed file, and each glob its own); below it, the previous
  copy is kept and the run fails, so a moved index or a renamed file cannot wipe a mirror.
  Every source gets `MIRROR-INDEX.md` (pages, their `when` labels, the source's notes) and
  `MIRROR-INDEX.json` (titles, descriptions, heading outlines with line numbers, last
  commits); `docs/upstream/INDEX.md` lists the sources.
- Agents read the mirror through the `upstream-docs` skill: `find` a page, `outline` it,
  `show` one section. `collect-docs` adds a source: survey, config entry, sync.
- `scripts/upstream/report-upstream.py` writes the pull request description: pages changed
  per tool; changes that touch this setup (managed setting keys, instruction files, skill
  folders, MCP); picked skills that changed upstream since their pinned commit; and skills
  new in the watched collections (`docs/upstream/catalogs.json`).
- A skill adapted from another repository is pinned in `skills/skills.lock` (repository,
  path, commit, license, local edits; `path` may be a list of files). When the report
  shows it changed upstream, remove the local copy, add the upstream version, re-apply the
  local edits, and update the pinned commit and `which-skill`. A pinned file deleted
  upstream is reported as removed: follow a rename to the new name; with no successor,
  delete the local copy.

## Backups and rollback

| Step | Record | Rollback |
|---|---|---|
| Instructions | `~/.local/state/ai-dotfiles/global-instructions/backup-*/manifest.json` | `python3 lib/install/instructions.py --uninstall` (restores the earliest backup) |
| Hooks | `~/.local/state/ai-dotfiles/settings/backup-*`; entries found by their command | `python3 lib/install/hooks.py --uninstall` |
| Launchd (the old daily-log pass, removed) | `~/.local/state/ai-dotfiles/launchd/backup-*`; the plist found by its marker | None: `daily-log schedule` schedules the plugin's pass |
| Settings | `~/.local/state/ai-dotfiles/settings/backup-*` | Copy the backed-up file back |
| MCP (Antigravity's file) | `~/.local/state/ai-dotfiles/mcp/backup-*` | Copy the backed-up file back |
| Skills, commands, Pi extension | `~/.local/state/ai-dotfiles/skills.json` (links this repo created) | `python3 lib/install/skills.py --uninstall` |
| Plugins | `~/.local/state/ai-dotfiles/plugins.json` (installed or taken over, per plugin and CLI; each `bin/` checkout's tag and commands); `settings/backup-*` for the edits to Claude's `settings.json` and Codex's `config.toml` | Empty the list and run `ai-dotfiles install`; `--uninstall` only lists what stays |
| Everything | the records above | `ai-dotfiles uninstall` |

## Glossary

- **Source:** a file under `config/` or `skills/` that an installer applies. Edit the
  source, never the destination.
- **Switch:** a CLI's `on` value in `ai-clis.json`; on means set up, off means taken out.
- **Managed key:** a settings key in `cli-settings.json`, either `enforce` or `default`;
  every other key belongs to the CLI or to you.
- **Local choice:** a `default` key whose live value differs from `cli-settings.json`; kept
  on purpose.
- **Mirror:** a machine-written copy of upstream docs under `docs/upstream/`; never edit it
  by hand. A **docs source** is one entry in `config/upstream-docs.json`, one folder there.
- **Floor:** the minimum number of pages a source must yield before its mirror is replaced.
- **Receipt:** a record of what a script created, so it never touches anything else.
- **Plugin:** an installable bundle (skills, commands, agents, hooks, MCP servers, commands
  for PATH) in its own GitHub repo; here, one listed in `config/plugins.json`.
- **Pin:** a plugin's exact version in `config/plugins.json`. Every CLI runs that version.
- **Release tag:** the git tag `<name>--v<version>` that marks a plugin release; a pin
  installs it.
- **Taken over:** a listed plugin that a CLI already had when first listed. Moved to the
  pin like any other, never removed.
- **Gap:** a plugin feature a CLI cannot load as shipped. Filled with the CLI's own feature
  where one exists, else documented; the plugin's job, not this repo's.
- **Emitted vs verified:** writing a config is not proof that it works. Verified means the
  CLI itself reports it (`mcp list`, a session listing the skill, `codex debug prompt-input`).
- **Flow switch:** the repo-local git config `worktree-guard.flow`, toggled by the person's
  `/worktree-flow` once they say yes: OK in a dialog on macOS; on Linux, a shown code typed at the
  controlling terminal (`/dev/tty`, never stdin), refused where there is none. An agent's call
  and a prompt the person did not type do not answer it (a program that drives a terminal of its
  own and reads the code could), and the guard refuses an agent's `git config` write of the key. A repo
  that is off gets nothing from the guard. Claude's `WorktreeCreate` hook still runs there, only to
  reproduce Claude's own default (a branch `worktree-<name>` from the session's HEAD).
- **Work name:** `<type>/<slug>` (for example `fix/prune-worktrees`), what a task is called. It
  names the worktree folder (`fix-prune-worktrees`) and, when shipped, the branch and the PR.
- **First-edit gate:** in a repo that is on, a session's first edit in the main checkout is
  stopped with "name this work"; `ai-dotfiles worktree new <type>/<slug>` makes the worktree, and
  the edits go there. Only the main checkout and `.claude/worktrees/` are gated or claimed.
- **Cap:** in a repo that is on, no new worktree while it holds the limit of ones not shipped
  (`skills/worktree-guard/limits.json`, 3): nothing pushed yet, commits on no remote (also after
  a push), or uncommitted files. A `worktree pr` checkout that is untouched does not count. The
  person passes it once with `worktree new` or `pr` `--over-cap`. A limit that cannot be read is
  not checked, and a warning names the file.
- **Ship:** an agent's finish in its worktree (`ai-dotfiles ship-pr`): checks, push, PR, worktree
  deleted. The person's `approve <n>` follows.
- **Leftover:** a linked worktree whose owner is gone. One with nothing to lose is deleted when a
  worktree is made or a session ends; one holding uncommitted files or unpushed commits stays,
  listed as LEFT BEHIND, until a session takes it over or `worktree rm` drops it
  (`rm --force` is the person's, not an agent's, on a worktree another live session owns or
  one holding uncommitted files; `git worktree remove`, `move` or `mv` and a recursive `rm` of a
  worktree the guard made, or one another session works in, are refused from an agent, which
  uses `worktree rm`).
- **Label:** the line on an agent's row in Herdr's sidebar, type › status › result: what the
  prompt is for, whose move it is, and what the move is when it is the person's
  (`execute › wait › ask`). The `herdr-title` hook sets it; see `features/herdr-title/SKILL.md`.
- **Run:** one web-teardown of one site, from the opening question to `end`; its raw
  **capture** (traffic, snapshots, cookies, storage, audits, logs) stays in the private folder
  for 14 days.
- **Evidence:** the numbered, redacted facts (E1, E2…) `web-teardown analyze` derives from a
  capture. A report claim is **observed** (cites its evidence) or **inferred** (says what it rests
  on).
- **Extra checks:** the GraphQL schema request, the API-doc addresses and the crawl; off unless
  the owner says yes at the start of each run.
- **Kind of address:** a route pattern; `/product/123` and `/product/456` are one kind. The crawl
  opens one page per kind.
- **Cloud environment:** the claude.ai settings a cloud session runs in: network level, variables and
  setup script. `scripts/cloud/environment.sh` is this repo's setup script.
- **Cloud session:** Claude Code on a VM Anthropic runs (claude.ai/code, the phone's Code tab,
  `claude --cloud`). It reads the clone, the cloud environment and the claude.ai account, never a
  Mac's home folder; see Cloud sessions.
