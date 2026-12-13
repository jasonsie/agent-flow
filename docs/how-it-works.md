# How it works

This repository holds the **installer**, the tool that sets up a person's AI tools from a folder the
person owns, and the core features it can turn on. You edit sources here; the installer copies and
merges them into each app's native files. What one person wants on their machine lives in their own
folder, not here. Earlier decision records are in git history: `git show 3507344:docs/adr/`.

## Layout

```text
package.json           the installer's package; bin/ is what `npx ai-dotfiles` runs (and `pack`)
install.sh             runs the installer on a person's folder; also run by hand from a bundle
lib/                   features.py (each feature's feature.json), door.py (`ai-dotfiles hook`),
                       commands.py, hook_entries.py, adapters/ (one per CLI)
  installer/           the installer: folder.py, run.py, adapt.py, security.py, pipe.py,
                       settings.py, mcp.py, core.py (core.json) and apps/<id>.json, one per app
features/              one folder per core feature: its code, tests, skills and feature.json
                       (small-commits, herdr-title, worktree-guard with worktree-flow, git,
                       statusline, upstream-docs)
skills/                this repo's own skills, each a core feature; skills.lock pins adapted ones
starter/               what `init` writes into a new folder
scripts/               ai-dotfiles (the command), agent_hooks.py and agent_hooks.ts (the CLIs'
                       hook formats), cloud_session.py, cloud/ (a cloud environment's setup),
                       upstream/ (the weekly docs sync), tests/
config/                this repo's own lists: cloud.json, upstream-docs.json
docs/                  how-it-works.md, installer-folder.md, agents/, upstream/ (mirrors)
.claude/settings.json  the hooks a cloud session on this repo runs; see Cloud sessions
```

## The flow

```text
A PERSON'S FOLDER          `npx ai-dotfiles`, typed in it
config.json           ─►   fetch the installer and the plugins into a temporary folder
rules.md, home/       ─►   install.sh: each plugin through the pipe ─► plan ─► wait ─► write
nodes/
config.lock.json      ◄─   what was installed (committed)
.local/installed.json ◄─   the receipt (git-ignored)

ON THE MACHINE
each app's folders               real files: skills, commands, personas, rules, settings keys,
                                 MCP servers, hook entries; the home/ copies
~/.local/share/ai-dotfiles/<v>/  the core's code
~/.local/bin/ai-dotfiles         linked into it
a hook fires                ─►   ai-dotfiles hook (the door) ─► every feature that wants it

WEEKLY  config/upstream-docs.json ─► scripts/upstream/sync-upstream.py ─► docs/upstream/ ─► review PR
```

- **Commands.** `npx ai-dotfiles init` writes a new folder from what the machine has. `npx ai-dotfiles` runs the
  whole flow. `check` prints the plan and writes nothing. `pack` writes `bundle.tgz` for a machine with no network,
  where its `install.sh` does the run. The name `ai-dotfiles` is not registered on npm, so never type the bare form:
  type `npx github:jasonsie/ai-dotfiles#v<version>` where this page says `npx ai-dotfiles`.
- **The plan** is shown first. A run that replaces a file the installer did not write, or removes one, waits for
  Enter when a terminal is attached. With no terminal it does not wait. It backs up a file that is not its own, or
  that changed since it wrote it, before replacing or removing it. A file it would write or remove that changed
  after the plan was made stops the run, which puts back what it wrote.
- **A shadowed rules file** (an `AGENTS.override.md` beside Codex's with content, or beside Pi's even empty) is a
  warning, and the rules file is still written: the override is your file. The rules take effect once you empty or
  remove it for Codex, and once you remove it for Pi.
- **A hidden default model** (a Pi `defaultModel` that `enabledModels` leaves out after the merge) blocks that key
  and its provider, and the rest of the run applies: it would write a value Pi then hides. A default the file
  holds that the merged `enabledModels` hides is a warning on every run, while `config.json` sets one of the three keys:
  the default is yours, and Pi or a hand edit can hide it later.
- **A moved app folder** (`CLAUDE_CONFIG_DIR`, `CODEX_HOME` or `PI_CODING_AGENT_DIR` pointing elsewhere) is a warning
  that names where the installer writes: the variable is yours, and may be set for this shell only.
- **The core's copy.** The apps call the core long after a run, so the named features' code is copied
  into the versioned folder. The person's folder and this checkout can then move without breaking a hook.
- **The door's Python.** While a named feature has hooks, the installer links
  `~/.local/state/ai-dotfiles/python3` to the Python it runs on (a venv's base Python), and the door starts
  that: a pyenv shim costs time on every tool call and may pick a project's older Python.
- **A cloud session** runs the same command on the folder `AI_DOTFILES_FOLDER` names (Cloud sessions).

Every field of the folder, each command and the security check are in
[installer-folder.md](installer-folder.md).

## A person's folder

`config.json` is the one file that says what a person wants: the installer version, the **apps**, core
features, plugins, pipe steps, settings keys and MCP servers. Beside it, `rules.md` is the global rules
every AI tool gets, `home/` mirrors the home folder for files the person writes, and `nodes/` holds their
own pipe steps. The owner's folder is the repo
[jasonsie/my-config](https://github.com/jasonsie/my-config).

- **The folder is the desired state.** A run installs what it names and takes off what it stopped naming.
- **Versions are exact** and only the person's edit moves one. The lock records what was installed.
- **An app is on when its key is in `apps`.** An app not named is never touched.

## Where each app reads things

Each app has one declaration in `lib/installer/apps/<id>.json`: where it reads skills, commands,
personas, rules, settings, MCP servers and hooks, and the command that shows it is installed. The paths
and formats are tabled in [installer-folder.md](installer-folder.md#the-apps). The differences that
shape a feature:

| | Claude Code | Codex CLI | Pi | Antigravity (CLI and IDE) |
|---|---|---|---|---|
| Project instructions | `CLAUDE.md`; `AGENTS.md` when no `CLAUDE.md` exists | `AGENTS.md` | `AGENTS.md`, else `CLAUDE.md` | `AGENTS.md`, `GEMINI.md` |
| Hooks | `~/.claude/settings.json` | `~/.codex/hooks.json`, run after approval in `/hooks` | none; extension files in `~/.pi/agent/extensions/` | `~/.gemini/config/hooks.json` |
| Status line | runs `ai-dotfiles statusline` | `tui.status_line`: Codex's own items | an extension draws the footer | runs the same command |
| MCP server guidance | server instructions | server instructions | server instructions | not documented |
| Explicit-only skill | `disable-model-invocation: true` | `agents/openai.yaml`: `policy.allow_implicit_invocation: false` | `disable-model-invocation: true` | none documented; may load implicitly |

Gemini CLI and Copilot CLI get what each has a format for, but no hooks: the door does not speak theirs.
Codex can be checked without a model call: `codex debug prompt-input "hi"` prints what it would send.

## Plugins and the pipe

A **plugin** is a package in its own repo, in the Claude Code plugin format, listed in a person's
`config.json` with a `name`, a `source` and an exact `version`. A repo source is fetched at the tag
`<name>--v<version>`. The installer takes each plugin through the **pipe** on a temporary copy: the
security check, then any script of the person's, then the adapter.

- **The security check** blocks a plugin whose files do not match what was fetched or locked, whose
  `package.json` is missing or names another version, that has a link leading outside it, an install
  script, or invisible characters. It runs offline and never runs plugin code.
- **The adapter adapts a plugin's format:** it writes the plugin's skills, commands and personas in each
  app's own format. A kind an app cannot load is named in the plan and not written.
- **Not carried:** a plugin's hooks, MCP servers, extensions and commands for PATH. The plan names each.
  A plugin's `bin/` is therefore not on PATH ([#323](https://github.com/jasonsie/ai-dotfiles/issues/323)).
- **Declared dependencies** are checked in the plan: a dependency is listed before its dependent, and the dependent
  is held to what is installed after the run, at an in-range version, for every app it goes to; otherwise it is
  blocked. A change to a dependency that would itself leave a plugin installed after the run out of range is held
  back instead, the plan naming that plugin as the run leaves it: the dependency stays as installed, and a removal
  held back is the one exception to "the machine follows the folder". A
  manifest name that differs from `config.json`'s blocks a plugin too.
- **On a name clash** the earlier plugin in `config.json` places the item, and the plan names the other.
- **A plugin stands on its own:** others install it through each tool's own plugin manager. The
  `portable-plugin` skill has the rules for that.

Matt Pocock's skills are a plugin: the adapted copies (`grilling`, `tdd`, `to-spec` and the rest) live in
the owner's fork, sieener/skill, released as `mattpocock-skills`.

## Principles

- **Shared behavior, native differences.** The same intent reaches each CLI through its native surface. A
  missing capability is documented, never shimmed. The shell is the one surface the CLIs share, so
  `web-teardown` drives its own pinned browser from there.
- **Real files, never links into the folder.** The installer writes copies and merges settings key by key,
  since each app writes its own state into its settings files. The exceptions are links into the core's
  copy: its command, the features' commands and skills, and Pi's extension files, which all run code beside
  them.
- **Global only what applies everywhere.** `rules.md` loads in every session of every project, so it holds
  only rules true in every repository and every CLI. Everything else lives in a project's `AGENTS.md` or
  in a skill, which loads on demand.
- **Never write through a link.** A link or a folder where a file goes stops the run.
- **Portable across machines.** No usernames, checkout paths or Homebrew prefixes in `bin/`, `config/`,
  `features/`, `lib/`, `scripts/`, `starter/` or `install.sh`; a test enforces this.
- **Safe by default.** `check` previews; a second run changes nothing; the installer backs up a file that is not its
  own, or that changed since it wrote it, before replacing or removing it; a failure puts back what was written; it
  removes only what its receipt lists.

## Settings: enforce and default

Under `apps.<id>.settings` a person wraps each key in a mode. `{"enforce": value}` is put back on every
run: approval policy, sandbox. `{"default": value}` is written only while the file lacks the key, and the
installer never claims it: model choices, and Claude Code's permission-dialog consent keys, which the app
writes back itself. The installer names no model. A key is a dotted path; in Codex's TOML, a top-level key
or `table.key`. Details: [installer-folder.md](installer-folder.md#the-apps).

## Memory

- **Across sessions:** the `handoff` skill writes the session's state to a temporary file
  that another session or CLI picks up; nothing in a repository tracks tasks.
- **Project memory:** the project's `AGENTS.md`, read natively by every CLI. When a
  project also has a `CLAUDE.md`, it links to `AGENTS.md` or imports it with `@AGENTS.md`.
- **Claude's auto memory** stays on as a per-machine, Claude-only scratchpad.

## Daily log

The daily logger is a work journal that belongs to the
[daily-log plugin](https://github.com/jasonsie/daily-log-plugin): its grammar, the `daily-log` command, the
04:00 day pass and `agent_sessions`, which reads each CLI's session transcripts. The installer carries a
plugin's skills, not its command or its schedule
([#323](https://github.com/jasonsie/ai-dotfiles/issues/323)).

`herdr-title` still reads `agent_sessions` from the checkout the old installer left under
`~/.local/share/ai-dotfiles/plugins/daily-log` (#323). Without it, it works with less: the model gets no
last reply, a usage-limit note goes unseen, and the hook's own message is all it reads.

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

One script, `features/statusline/statusline.py`, draws the status line in Claude Code and Antigravity. The
`statusline` feature adds each app's `statusLine` key, which runs `ai-dotfiles statusline` with the
session as JSON on stdin and shows what it prints. Pi runs no command for its footer: an extension,
`features/statusline/statusline.ts`, replaces it and draws the same lines natively, in Pi's theme colours.
Each payload, and Pi's session, is turned into one set of facts; the golden cases in
`features/statusline/tests/statusline_cases.json` (facts in, lines out) are passed by both renderers, so a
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
  **Pi**'s footer is ours (`features/statusline/statusline.ts`): line 1 shows the session's name after the
  folder, the model's name, the provider its id names (`agy-cli`), the thinking level in place
  of an effort, `→ model` for the model a virtual one sent the last request to, and Pi's version;
  other extensions' statuses get a fourth line. A narrow pane drops, in order, the version, the
  session name and the route, then shortens the folder from the left (`…/ai/ai_dotfiles`), down to
  `…` when it only repeats the work name; line 3 drops the window that resets furthest away
  first, the cost last; `…` cuts a line only when nothing else fits. The hooks extension (`scripts/agent_hooks.ts`)
  sets a footer status, `worktree`, with the work name, set and cleared by the same next-call
  answer; the footer shows it in place of the branch, as Antigravity's line does. A resumed Pi
  session shows it after its worktree next changes.
- The script never fails: bad input prints what it can and exits 0.

## Approve

When the user has reviewed an agent's branch and says "approve", the `approve` skill lands
it. The agent commits (small-commits) and writes the PR body (pr skill); then
`ai-dotfiles approve --title T --body-file F` runs the git step skills in order.

```text
features/git/                          a bundle; the installer links each skill by its own name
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
(its synced skills and connectors). Nothing a run writes on a Mac reaches it:
`~/.claude`, `~/.claude.json` and `~/.local/bin` stay on the Mac. A cloud session gets the person's
rules, settings and skills from their folder (below). On this repo, the committed
`.claude/settings.json` adds:

```text
.claude/settings.json   two hooks, each run only when CLAUDE_CODE_REMOTE is true
  SessionStart          scripts/cloud_session.py start: scripts/ first on PATH through
                          CLAUDE_ENV_FILE, so ai-dotfiles is the clone's own
  PreToolUse on Bash    the door (ai-dotfiles hook), which runs the cloud features: small-commits
```

- **On a Mac nothing changes.** The gate is false there, so only the user-level hooks run. A
  failure in `start` is named in the session's context. `scripts/tests/test_cloud.py` runs both
  hooks against a temporary clone.
- **Gaps, documented rather than emulated:**
  - **One repository, outside Projects:** a session with several repositories, or a thread in a
    claude.ai Project, runs none of the repo's hooks, so it gets none of the above.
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
    `CLAUDE_CODE_PLUGIN_DIRS`, which the environment below sets up. MCP servers come from the
    person's folder; the Trusted network level does not allow context7's host.
  - **Settings:** a Mac's user settings are not read. Set `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` on the
    environment, and pick `/model` and `/effort` per session (`CLAUDE_CODE_EFFORT_LEVEL` would
    override `/effort` in every session). Whether `/advisor` works in the cloud is unverified.
  - **Network:** a new environment's network level is Trusted ("Limited" in the dialog): package
    registries and GitHub. Other hosts answer `403 host_not_allowed` until the level is Custom or
    Full.
- **Every repository, through the cloud environment.** A cloud environment's setup script sets up
  every session started in it, whatever the repo. Paste `scripts/cloud/environment.sh`
  as the setup script of the environment the sessions use (here, Default), and set two variables:
  `AI_DOTFILES_FOLDER=<git URL of your folder>`, and the one the report's last line gives,
  `CLAUDE_CODE_PLUGIN_DIRS=/opt/ai-plugins/web-clipper:/opt/ai-plugins/zkfy`.
  The script clones this repo to `/opt/ai-dotfiles` and runs `scripts/cloud/setup.sh`:

  ```text
  ai-dotfiles         linked into /usr/local/bin
  folder hook         a SessionStart hook in the VM's ~/.claude/settings.json (below)
  plugins             each one in config/cloud.json's plugins, at its pinned tag, in /opt/ai-plugins;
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
  - **A session on this repo** in that environment also runs the repo's own hooks, so with
    `AI_DOTFILES_FOLDER` set the commit gate runs twice with one verdict. Its skills are those of the
    installer release the folder names, not the branch's: an edit to a skill is not previewed there.
- **A person's folder, through the one command** (#212). With `AI_DOTFILES_FOLDER=<git URL>` set,
  each session clones it and runs the command there. The folder is what brings rules, settings, core
  skills and the commit gate; without it a session has the plugins and the `ai-dotfiles` command, and
  is told so at start.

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
  - **A plugin the folder places** is left out of `config/cloud.json`'s plugins, or its skills show twice.
  - **The installer version** `config.json` names does the run, so it must be one that knows cloud runs.
  - **A failure** leaves the plugins and the command; rules, settings and skills may be missing.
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
  3. ls ~/.claude/skills | wc -l; can you invoke grilling, which-skill and tdd? Is approve absent?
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

- **Backups.** The installer backs up a file that is not its own, or that changed since it wrote it, before replacing
  or removing it, and an app's settings, MCP or hook file each time it rewrites one. Backups go in
  `~/.local/state/ai-dotfiles/installer/backups/<time>/`, path for path. A file it replaced comes back when the name
  that placed the new one leaves `config.json`.
- **Private files.** A run that writes leaves the receipt `0o600`, and a receipt that group or others can reach is
  reason enough to write; the backup folders, `backups/` and each run's, are `0o700`. A settings, MCP or hook file the
  installer creates is `0o600`, and one already there keeps its mode. A file an app's own command creates has the app's
  mode. A `home/` copy takes its source's mode whenever the installer writes it (its content changed), so a mode change
  alone in `home/` is not carried to the machine; onto a file already there, group and others get no permission that
  file did not give them.
- **A failed run** puts back every file it wrote, undoes each app command it ran and deletes the backups it
  made. A file saved by someone else after the run wrote it is left and named, and then the backups are kept.
  A run that succeeds removes no backup. Ctrl-C while an app's own command runs also runs that command's undo,
  and names the command when the undo fails.
- **Going back a version** is typing the earlier version into `config.json` and running again.
- **Leaving** is a `config.json` that names nothing, with `home/` deleted. The run removes what the installer
  placed and puts back each file it had replaced. What stays: the backups; each `default` key; the settings, MCP
  and hook files the run created, emptied of its entries; app folders; and, if you keep `home/`, its copies.
- **A claimed file** (one that already matched `home/` before the first run) stays where it is when you take it
  out of `home/` unchanged, since the installer never wrote it. Its first replacement is backed up and waited for.

## Standing decisions

What still governs the code from the design of the installer (spec #191). Comments in `lib/installer/`,
`bin/` and `install.sh` cite these numbers. The design record, with the interview and the options rejected,
is in git history: `git log --diff-filter=D -- docs/plans/portable-helper.md`, the commit before the
deletion.

**Scope and shape**

- **D1** The installer is for anyone, each with their own folder, so nothing of the owner's ships in it.
- **D4, D5, D45, D50** The core is small: the installer, the door and the adapters, plus the features this
  repo's hooks and skills need. Other collections are plugins, whose programs and app installs are not this
  repo's: it writes config and never installs an app.
- **D7** What runs through the door is core; a plugin is content. So a plugin's hooks are not carried: that
  needs a written contract for the door to wire, which does not exist.
- **D8** `reference/dotfiles` is the template of a person's folder, not a plugin.
- **D10, D56** One `config.json` says what is on; `home/` mirrors `~`.
- **D14** macOS and Linux; Windows is refused. The flow switch's dialog has a terminal form for Linux.
- **D15** The run is Python 3.11, standard library only; `npx` is a thin Node downloader.
- **D33** Herdr, Ghostty and Neovim are apps beside the AI ones, as plain `home/` copies, because the first
  brief set them all up.
- **D49** The name `ai-dotfiles` stays until this repo and the app-side one are joined.
- **D57** The tool is called the installer (issues up to #214 call it the helper).
- **D58** The repo's layout is the one under Layout.

**The run**

- **D12** A plugin is an npm package: it is fetched with `npm pack --ignore-scripts`, so nothing of it runs,
  and one with an install script is blocked.
- **D13, D48** A plugin entry names a source and an exact version; a repo source is fetched at a tag. No
  `latest` and no range.
- **D44** Offline means the install: what an app fetches when it runs is the app's business. Nothing checks
  for updates by itself.
- **D16, D17, D18** The person's folder wins, and what will happen is shown before it happens. A run that
  removes a file, or replaces one it did not write or that changed since, waits for a key when a terminal is
  there; updating its own unchanged file does not. No flag changes that.
- **D32, D43** No store of plugins is kept: they are fetched into a temporary folder that is deleted. The
  one folder that stays is the core's code, which hooks call long after the run.
- **D35, D36** `config.lock.json` (committed) says what was installed; `.local/installed.json` (ignored)
  says which paths this machine got.
- **D46, D47** A run takes off what `config.json` stopped naming, only what the receipt lists, so there is
  no uninstall.
- **D55** Tests go through three seams: the run over three folders, the `npx` command with folders as
  sources, and the door.

**The pipe and the adapters**

- **D22, D23** The core adapts a plugin's content to each app's format; what a plugin ships for one app is
  ignored. A feature an app lacks is documented, not emulated.
- **D24, D25** A plugin goes through the check and the adapter once; one that already exists, with the same
  version, files and adapter revision, is skipped.
- **D26, D34, D51** One command fetches, checks, adapts, plans, waits and writes. The pipe runs in Python,
  so a plugin placed by hand is checked too.
- **D27** Skills, commands and personas are carried; hooks, MCP servers, extensions and PATH commands are
  not.
- **D28** On a name clash the earlier plugin wins and the plan names the loser.
- **D29** The security check is static and offline: it blocks clear tampering and only notes risky code.
- **D30** `which-skill` is generated from the skills actually installed, so it never points at a missing one.
- **D37** A person may add their own pipe scripts; a plugin never brings a step.
- **D52** A bundle holds the installer and the plugins with their checksums; the folder travels by itself.

**The apps and the files**

- **D2** The shipped config names no model.
- **D19** `init` copies what the person already has, so the first run changes none of it.
- **D20** A command uses the folder it is run in: no flag, no remembered path (`install.sh` still takes `--person` and `--home` for tests; `docs/installer-folder.md`).
- **D21** A feature runs only when `config.json` names it, and `init` names them all.
- **D38** Codex, Pi, Gemini CLI and Copilot CLI read one skill folder, so a skill is written there once.
- **D39** The Claude desktop app gets no files: its config holds credentials, and its Code tab reads Claude
  Code's.
- **D40** Gemini CLI and Antigravity are two apps that share `~/.gemini/GEMINI.md`.
- **D41** A named app gets its files whether or not it is installed; installing it is the person's job.
- **D42** An MCP server is added through the app's own command when the app is there, else written into its
  file.
- **D53, D54** Global rules are one `rules.md`; a `home/` file is a copy, and a copy changed on the machine
  is backed up and replaced.

## Glossary

- **Installer:** the tool this repo ships, run by `npx ai-dotfiles` or a bundle's `install.sh`. Issues up
  to #214 call it the helper.
- **Feature:** two uses. In the code, a folder under `features/` with a `feature.json`. In `config.json`,
  a name under `features`: one of those, or one of this repo's skills.
- **`ai-dotfiles`:** two programs. `npx` with the `github:` address runs the installer; the `ai-dotfiles`
  command in `~/.local/bin` runs the core (the door, the status line, the features' commands).
- **App:** one program the installer sets up: an agent CLI, Claude's desktop app, Herdr, Ghostty or Neovim;
  one declaration each in `lib/installer/apps/`.
- **A person's folder:** the folder a person owns that says what their machine gets (`config.json`,
  `rules.md`, `home/`, `nodes/`).
- **Pipe:** the ordered steps each plugin goes through on a temporary copy: the security check, the
  person's scripts, the adapter.
- **Plan:** the list of what a run would change, shown before anything is written; `check` stops there.
- **Lock:** `config.lock.json`, the versions, checksums and adapter revision installed. Committed.
- **Receipt:** `.local/installed.json`, what this machine got, so a run never touches anything else.
- **Bundle:** `bundle.tgz`, the installer and every named plugin with checksums, for a machine with no
  network.
- **Plugin:** a package in its own repo whose skills, commands and personas the installer places. Its hooks,
  MCP servers, extensions and PATH commands are not carried.
- **Pin:** a plugin's exact `version` in `config.json`; a repo source is fetched at the tag
  `<name>--v<version>`. A cloud environment's pins are in `config/cloud.json`.
- **Core:** the installer's code and the features it can turn on, copied to
  `~/.local/share/ai-dotfiles/<version>/`.
- **Gap:** something an app cannot load, or the installer does not carry. Named in the plan or the docs,
  never emulated.
- **Settings key:** a key under `apps.<id>.settings`, `enforce` (put back each run) or `default` (written
  only when missing); every other key belongs to the app or the person.
- **Mirror:** a machine-written copy of upstream docs under `docs/upstream/`; never edit it
  by hand. A **docs source** is one entry in `config/upstream-docs.json`, one folder there.
- **Floor:** the minimum number of pages a source must yield before its mirror is replaced.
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
  (`features/worktree-guard/limits.json`, 3): nothing pushed yet, commits on no remote (also after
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
- **Teardown run:** one web-teardown of one site, from the opening question to `end`; its raw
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
