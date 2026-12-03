// Pi's footer, replaced by the status line Claude Code and Antigravity show (scripts/statusline.py):
//
//   📁 ~/repo  🌿 main  🤖 Claude Opus 5.5 · agy-cli · medium  📟 v1.7.0
//   🧠 Context: 72% [=======---]
//   ⏳ 13% → 14:20  35% → Thu 08:00  💰 $0.14
//
// Pi draws it natively, in its theme's colours, on every frame. `renderLines` turns a set of facts into
// the lines and holds no Pi import, so node runs it alone: it passes the golden cases in
// scripts/tests/statusline_cases.json, as statusline.py does, which keeps the two renderers in step.
// The extension gathers the facts: what is slow (git, the worktree record) once per session and per
// branch change, the rest from Pi's context per frame. The rate-limit windows are asked of
// `ai-dotfiles statusline limits --json` (the door beside this file), which picks the gateway
// account as statusline.py does, in the background at session start, on a model change, at each
// turn end and at the next reset; when no gateway answers, the last windows stay until they reset. Linked into ~/.pi/agent/extensions/ by
// lib/install/skills.py, beside the hooks extension (scripts/agent_hooks.ts); the two never import
// each other.
import { execFile, execFileSync } from "node:child_process";
import { readFileSync, realpathSync } from "node:fs";
import { basename, dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

export type Window = { label: string; used: number; resets: number | null };
export type Facts = {
  folder: string;
  branch?: string;
  worktree?: string;
  model?: string;
  route?: string;
  details?: string[];
  version?: string;
  context_left?: number | null;
  windows?: Window[];
  cost?: number | null;
  session?: string; // Pi: the session's name
  routed?: string; // Pi: the model a virtual model sent the last request to
  statuses?: string[]; // Pi: other extensions' status texts, in key order
};
export type Paint = (role: string, text: string) => string;
export type Options = { now: number; tzMinutes: number; width?: number; paint: Paint };

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
// statusline.py's colour roles, in the theme's tokens (spec #164, decision 6).
const THEME_TOKENS: Record<string, string> = {
  dir: "mdLink", git: "success", model: "accent", detail: "muted", version: "dim",
  ctx: "success", ctx_warn: "warning", ctx_crit: "error", limits: "warning", cost: "warning",
};

// Python's round(): a half goes to the even neighbour, so both renderers show the same figure.
function roundHalfEven(value: number): number {
  const floor = Math.floor(value);
  const diff = value - floor;
  if (diff !== 0.5) return Math.round(value);
  return floor % 2 === 0 ? floor : floor + 1;
}

// '14:00' today, 'Thu 08:00' on another day, in the zone `tzMinutes` east of UTC.
function clock(at: number, now: number, tzMinutes: number): string {
  const when = new Date((at + tzMinutes * 60) * 1000);
  const today = new Date((now + tzMinutes * 60) * 1000);
  const hm = `${String(when.getUTCHours()).padStart(2, "0")}:${String(when.getUTCMinutes()).padStart(2, "0")}`;
  const sameDay = when.toISOString().slice(0, 10) === today.toISOString().slice(0, 10);
  return sameDay ? hm : `${WEEKDAYS[when.getUTCDay()]} ${hm}`;
}

function placeLine(facts: Facts, paint: Paint): string {
  const parts = ["📁 " + paint("dir", facts.folder) + (facts.session ? paint("detail", ` • ${facts.session}`) : "")];
  const lastPart = facts.folder.replace(/\/+$/, "").split("/").pop();
  const worktree = facts.worktree && facts.worktree.replaceAll("/", "-") !== lastPart ? facts.worktree : ""; // not when the folder ends in it
  if (facts.branch) parts.push("🌿 " + paint("git", facts.branch + (worktree ? ` ⎇ ${worktree}` : "")));
  const details = [...(facts.route ? [facts.route] : []), ...(facts.details ?? [])].map((d) => ` · ${d}`).join("")
    + (facts.routed ? ` → ${facts.routed}` : "");
  parts.push("🤖 " + paint("model", facts.model || "?") + (details ? paint("detail", details) : ""));
  if (facts.version) parts.push("📟 " + paint("version", `v${facts.version}`));
  return parts.join("  ");
}

function contextLine(left: number | null | undefined, paint: Paint): string {
  const known = typeof left === "number";
  const filled = known ? Math.floor(left / 10) : 0;
  const role = !known || left > 40 ? "ctx" : left > 20 ? "ctx_warn" : "ctx_crit";
  const bar = "=".repeat(filled) + "-".repeat(10 - filled);
  return "🧠 " + paint(role, `Context: ${known ? `${left}%` : "?"} [${bar}]`);
}

function usageLine(windows: Window[], cost: Facts["cost"], now: number, tzMinutes: number, paint: Paint): string {
  const shown = windows.map((w) => paint("limits", `${w.label} ${roundHalfEven(w.used)}%`.trimStart())
    + (w.resets ? paint("detail", ` → ${clock(w.resets, now, tzMinutes)}`) : ""));
  const parts = shown.length ? ["⏳ " + shown.join("  ")] : [];
  if (typeof cost === "number" && cost > 0) parts.push("💰 " + paint("cost", `$${cost.toFixed(2)}`));
  return parts.join("  ");
}

const ANSI = /\x1b\[[0-9;]*m/y;
const ZERO_WIDTH = /[\u0300-\u036F\u200B-\u200F\uFE00-\uFE0F]/u;
const WIDE = /\p{Emoji_Presentation}|[\u1100-\u115F\u2E80-\uA4CF\uAC00-\uD7A3\uF900-\uFAFF\uFF00-\uFF60\uFFE0-\uFFE6]/u;

// Each character with the columns it takes, colour codes taking none; as Pi's visibleWidth counts the
// footer's characters (emoji, and a character an emoji selector follows, take two).
function* cells(text: string): Generator<[string, number]> {
  const chars = [...text];
  for (let i = 0; i < chars.length; i++) {
    if (chars[i] === "\x1b") {
      ANSI.lastIndex = 0;
      const rest = chars.slice(i).join("");
      const code = ANSI.exec(rest)?.[0];
      if (code) {
        yield [code, 0];
        i += [...code].length - 1;
        continue;
      }
    }
    const char = chars[i];
    const wide = WIDE.test(char) || chars[i + 1] === "\uFE0F";
    yield [char, ZERO_WIDTH.test(char) ? 0 : wide ? 2 : 1];
  }
}

export function displayWidth(text: string): number {
  let width = 0;
  for (const [, columns] of cells(text)) width += columns;
  return width;
}

// The text cut to `width` columns with "…" at the end, colour codes kept.
function truncate(text: string, width: number): string {
  if (displayWidth(text) <= width) return text;
  let out = "";
  let used = 0;
  for (const [char, columns] of cells(text)) {
    if (used + columns > width - 1) break;
    out += char;
    used += columns;
  }
  return out + "…" + (out.includes("\x1b") ? "\x1b[0m" : "");
}

const plainPaint: Paint = (_role, text) => text;

// Line 1, narrowed by dropping, in order: version, session name, route (and the routed model); then
// the folder shortened from the left one segment at a time (spec #164, decision 7); then, when the
// folder's last part is the branch's work name, the folder alone (decision 11: named once).
function placeFits(facts: Facts, width: number): Facts {
  let narrowed = { ...facts, version: "" };
  const tries = [facts, narrowed];
  narrowed = { ...narrowed, session: "" };
  tries.push(narrowed);
  narrowed = { ...narrowed, route: "", routed: "" };
  tries.push(narrowed);
  const segments = facts.folder.split("/");
  for (let i = 1; i < segments.length; i++) tries.push({ ...narrowed, folder: `…/${segments.slice(i).join("/")}` });
  // Last, a folder that only repeats the work name the branch shows (a guard worktree's) goes to "…".
  if (facts.branch && segments[segments.length - 1] === facts.branch.replaceAll("/", "-")) tries.push({ ...narrowed, folder: "…" });
  return tries.find((tried) => displayWidth(placeLine(tried, plainPaint)) <= width) ?? tries[tries.length - 1];
}

// Line 3's windows, narrowed by dropping the one that resets furthest away until the line fits.
function windowsFit(windows: Window[], cost: Facts["cost"], now: number, tzMinutes: number, width: number): Window[] {
  const kept = [...windows];
  while (kept.length && displayWidth(usageLine(kept, cost, now, tzMinutes, plainPaint)) > width) {
    const furthest = kept.reduce((far, w) => ((w.resets ?? Infinity) >= (far.resets ?? Infinity) ? w : far));
    kept.splice(kept.indexOf(furthest), 1);
  }
  return kept;
}

export function renderLines(facts: Facts, options: Options): string[] {
  const { now, tzMinutes, width, paint } = options;
  const fits = typeof width === "number";
  const windows = (facts.windows ?? []).filter((w) => w.resets == null || w.resets > now);
  const place = fits ? placeFits(facts, width) : facts;
  const shownWindows = fits ? windowsFit(windows, facts.cost, now, tzMinutes, width) : windows;
  const lines = [placeLine(place, paint), contextLine(facts.context_left, paint)];
  const usage = usageLine(shownWindows, facts.cost, now, tzMinutes, paint);
  if (usage) lines.push(usage);
  if (facts.statuses?.length) lines.push(facts.statuses.join(" "));
  return fits ? lines.map((line) => truncate(line, width)) : lines;
}

// --- The extension: gathering the facts in Pi ---

function tilde(folder: string, home = process.env.HOME ?? ""): string {
  if (!home) return folder;
  const inside = relative(resolve(home), resolve(folder));
  if (inside === "") return "~";
  return inside.startsWith("..") || inside.startsWith(sep) ? folder : `~${sep}${inside}`;
}

function git(cwd: string, args: string[]): string[] {
  try {
    return execFileSync("git", ["-C", cwd, ...args], { encoding: "utf8", timeout: 2000, stdio: ["ignore", "pipe", "ignore"],
      env: { ...process.env, GIT_OPTIONAL_LOCKS: "0" } }).trim().split("\n");
  } catch {
    return [];
  }
}

// The work name in the record next to a worktree under <repo>/.claude/worktrees/<folder>, as statusline.py reads it.
function folderWork(folder: string): string {
  const parts = resolve(folder).split(sep);
  for (let i = 0; i < parts.length - 2; i++) {
    if (parts[i] === ".claude" && parts[i + 1] === "worktrees") {
      try {
        const work = JSON.parse(readFileSync(join(parts.slice(0, i + 2).join(sep), `${parts[i + 2]}.json`), "utf8"))?.work;
        return typeof work === "string" ? work : "";
      } catch {
        return "";
      }
    }
  }
  return "";
}

type Place = { work: string; branch: string; worktree: string };

// What git and the worktree record say of the folder, read once per session and branch change: the
// record's work name, the branch (the short commit when detached) and a linked worktree's folder name.
function placeFacts(cwd: string, branch: string | null): Place {
  const work = folderWork(cwd);
  if (work || !branch) return { work, branch: "", worktree: "" };
  const [gitDir, commonDir, top] = git(cwd, ["rev-parse", "--git-dir", "--git-common-dir", "--show-toplevel"]);
  const linked = Boolean(gitDir && commonDir && resolve(cwd, gitDir) !== resolve(cwd, commonDir));
  const shown = branch === "detached" ? git(cwd, ["rev-parse", "--short", "HEAD"])[0] ?? "" : branch;
  return { work, branch: shown, worktree: linked && top ? basename(top) : "" };
}

// (branch, worktree) as statusline.py shows them: a work name in place of the branch, the record's
// beside the folder first, then the one the hooks extension's `worktree` status names (the session
// was moved to a worktree its folder is not in).
function shownPlace(place: Place, worktreeStatus: string | undefined): { branch: string; worktree: string } {
  const work = place.work || worktreeStatus || "";
  return work ? { branch: work, worktree: "" } : { branch: place.branch, worktree: place.worktree };
}

const WORKTREE_STATUS = "worktree"; // the key scripts/agent_hooks.ts sets

function otherStatuses(statuses: ReadonlyMap<string, string>): string[] {
  return [...statuses.entries()].filter(([key]) => key !== WORKTREE_STATUS).sort(([a], [b]) => a.localeCompare(b))
    .map(([, text]) => String(text).replace(/[\r\n\t]/g, " ").replace(/ +/g, " ").trim());
}

function modelFacts(model: any, thinking: string): Pick<Facts, "model" | "route" | "details"> {
  const id = String(model?.id ?? "");
  const name = String(model?.name || id || "?").split(" · ")[0];
  const route = id.includes("/") ? id.split("/")[0] : "";
  const details = model?.reasoning ? [thinking && thinking !== "off" ? thinking : "thinking off"] : [];
  return { model: name, route, details };
}

// Cost, whether the model has replied yet, and the model that sent the last reply, from the session's
// assistant messages (they name the physical model, also behind a virtual one).
function sessionFacts(entries: any[]): { cost: number; replied: boolean; lastModel: string } {
  let cost = 0;
  let replied = false;
  let lastModel = "";
  for (const entry of entries) {
    if (entry?.type === "message" && entry.message?.role === "assistant") {
      replied = true;
      cost += entry.message.usage?.cost?.total ?? 0;
      lastModel = String(entry.message.model ?? "");
    }
  }
  return { cost, replied, lastModel };
}

const VIRTUAL_MODEL_API = "pi-virtual"; // Pi's api id of a virtual model (docs/virtual-models.md)

const LIMITS_TIMEOUT = 5_000;
const MAX_TIMER = 2 ** 31 - 1; // setTimeout's longest delay, in ms

export default async function (pi: any) {
  // Pi resolves its own packages for an extension; plain node (the tests) has neither, so each falls back.
  const { VERSION } = await import("@earendil-works/pi-coding-agent").catch(() => ({ VERSION: "" }));
  const { truncateToWidth } = await import("@earendil-works/pi-tui")
    .catch(() => ({ truncateToWidth: (line: string, _width: number, _ellipsis?: string) => line }));
  const door = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "ai-dotfiles");
  let windows: Window[] = [];
  let rerender = () => {};
  let resetTimer: ReturnType<typeof setTimeout> | undefined;
  let asked = 0; // the newest lookup's number: an older one that answers late is dropped

  function scheduleReset(ctx: any) {
    clearTimeout(resetTimer);
    const now = Date.now() / 1000;
    const next = Math.min(...windows.map((w) => w.resets ?? Infinity).filter((at) => at > now));
    if (!Number.isFinite(next)) return;
    resetTimer = setTimeout(() => refreshLimits(ctx), Math.min(MAX_TIMER, (next - now) * 1000 + 1000));
    resetTimer.unref?.();
  }

  function refreshLimits(ctx: any) {
    const model = ctx.model;
    const mine = ++asked;
    if (!model?.id) return;
    const args = ["statusline", "limits", "--json", "--model", String(model.id), "--gateway", String(model.baseUrl ?? ""),
                  "--session", String(ctx.sessionManager?.getSessionId?.() ?? "")];
    try {
      execFile(door, args, { timeout: LIMITS_TIMEOUT, encoding: "utf8" }, (error, stdout) => {
        if (error || mine !== asked) return;
        try {
          const found = JSON.parse(stdout);
          if (found?.answered !== true || !Array.isArray(found.windows)) return; // keep what is shown
          windows = found.windows;
          scheduleReset(ctx);
          rerender();
        } catch {
          // not JSON: keep what is shown
        }
      });
    } catch {
      // never breaks the footer
    }
  }

  pi.on("model_select", (_event: any, ctx: any) => {
    windows = []; // another model's account, not this one's
    refreshLimits(ctx);
  });
  pi.on("turn_end", (_event: any, ctx: any) => refreshLimits(ctx));
  pi.on("session_shutdown", () => clearTimeout(resetTimer));

  pi.on("session_start", (_event: any, ctx: any) => {
    refreshLimits(ctx);
    ctx.ui?.setFooter?.((tui: any, theme: any, footer: any) => {
      rerender = () => tui.requestRender();
      let place = placeFacts(ctx.sessionManager.getCwd(), footer.getGitBranch());
      const unsubscribe = footer.onBranchChange(() => {
        place = placeFacts(ctx.sessionManager.getCwd(), footer.getGitBranch());
        tui.requestRender();
      });
      let session = { leaf: undefined as unknown, cost: 0, replied: false, lastModel: "" };
      const paint: Paint = (role, text) => theme.fg(THEME_TOKENS[role] ?? "dim", text);
      return {
        dispose: unsubscribe,
        invalidate() {},
        render(width: number): string[] {
          const leaf = ctx.sessionManager.getLeafId?.();
          if (leaf !== session.leaf) session = { leaf, ...sessionFacts(ctx.sessionManager.getEntries()) };
          const percent = ctx.getContextUsage?.()?.percent;
          const statuses: ReadonlyMap<string, string> = footer.getExtensionStatuses?.() ?? new Map();
          const virtual = ctx.model?.api === VIRTUAL_MODEL_API;
          const facts: Facts = {
            folder: tilde(ctx.sessionManager.getCwd()),
            session: ctx.sessionManager.getSessionName?.() || "",
            ...shownPlace(place, statuses.get(WORKTREE_STATUS)),
            ...modelFacts(ctx.model, pi.getThinkingLevel?.() ?? ""),
            routed: virtual && session.lastModel ? session.lastModel : "",
            statuses: otherStatuses(statuses),
            version: VERSION,
            context_left: session.replied && typeof percent === "number" ? Math.max(0, Math.min(100, Math.floor(100 - percent))) : null,
            windows,
            cost: session.cost,
          };
          const now = Date.now() / 1000;
          const tzMinutes = -new Date().getTimezoneOffset();
          return renderLines(facts, { now, tzMinutes, width, paint }).map((line) => truncateToWidth(line, width, "…"));
        },
      };
    });
  });
}
