#!/usr/bin/env node
// Port 1: connects the studio to desktop and coding AIs.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { APP, HOME, VENV, hasWeb, isWindows, learnYouTube, run, setup, setupWeb, venvPython } from "./runtime.mjs";

// The npm name works once the package is published. The GitHub form always runs the owner's code.
const RUN = "npx github:fearlessgrowth300-coder/anti-slop-studio-os";
const HELP = `Anti-Slop Studio OS

Start each line with: ${RUN}

  install                       connect every supported app found on this computer
  install --apps cursor,vscode  connect only these
  install --rules               also add the standing rule to AGENTS.md in this folder
  install --web                 also install the web page check (about 45 MB, uses your Chrome or Edge)
  install --dry-run             show what would change, and change nothing
  status                        what is connected, and does the server start
  learn-youtube                 learn from thousands of openly licensed YouTube transcripts (downloads about 385 MB,
                                then deletes it). More with --files 3, another language with --language fr
  uninstall                     undo all of it
  setup                         only prepare the engine, for the Node SDK

Apps: claude-code, codex, claude-desktop, cursor, windsurf (Devin Desktop), vscode`;

const NAME = "anti-slop-studio-os";
const OLD_NAME = "anti-slop-studio"; // before version 1.2
const RULE_START = "<!-- anti-slop-studio:start -->";
const RULE_END = "<!-- anti-slop-studio:end -->";
const RULE = `# Anti-Slop Studio

At the start of every user message, call the \`start_studio_pipeline\` tool with the user's exact words before you do anything else.
If it says no studio work is needed, answer normally. Otherwise follow the steps it returns.
Never show a draft that has not come back as PASSED or RELEASED. If a tool answers LOCKED, finish the missing step.`;

const home = (...parts) => path.join(os.homedir(), ...parts);
const appData = isWindows ? process.env.APPDATA || home("AppData", "Roaming")
  : process.platform === "darwin" ? home("Library", "Application Support") : process.env.XDG_CONFIG_HOME || home(".config");
const devinConfig = isWindows ? path.join(appData, "devin") : home(".config", "devin");
const slash = (p) => (isWindows ? p.replaceAll("\\", "/") : p);
const script = (name) => slash(path.join(APP, "mcp_server", name));

let dryRun = false;
const notes = [];

// ------------------------------------------------------------------ files

class Unreadable extends Error {}

function readJson(file) {
  if (!fs.existsSync(file)) return {};
  const text = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  if (!text.trim()) return {};
  try {
    const data = JSON.parse(text);
    if (data && typeof data === "object" && !Array.isArray(data)) return data;
  } catch { /* handled below */ }
  throw new Unreadable(file);
}

function write(file, text) {
  if (dryRun) return console.log(`    would write ${file}`);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const backup = `${file}.before-anti-slop`;
  if (fs.existsSync(file) && !fs.existsSync(backup)) fs.copyFileSync(file, backup);
  fs.writeFileSync(file, text);
}

/** Change a JSON file. A file with comments is left alone, because rewriting it would delete them. */
function editJson(file, change, snippet) {
  let data;
  try {
    data = readJson(file);
  } catch (error) {
    if (!(error instanceof Unreadable)) throw error;
    if (!snippet && !fs.readFileSync(file, "utf8").includes(NAME)) return true; // nothing of ours in it
    const wanted = {};
    change(wanted);
    notes.push(`${file} has comments or isn't valid JSON, so it was not changed.`
      + (snippet ? ` Merge this in yourself:\n${JSON.stringify(wanted, null, 2)}` : " Remove the anti-slop-studio-os entries yourself."));
    return false;
  }
  const before = JSON.stringify(data);
  change(data);
  if (JSON.stringify(data) !== before) write(file, JSON.stringify(data, null, 2) + "\n");
  return true;
}

// ------------------------------------------------------------ MCP entries

const serverEntry = () => ({ command: slash(venvPython), args: [script("server.py")] });
const isWrapped = (entry) => Array.isArray(entry?.args) && entry.args.includes("--wrap") && String(entry.args[0]).includes(".anti-slop-studio");

/** Add our server, and put the lock in front of any Blender server that is already there. */
function addServers(key, extra = {}) {
  return (data) => {
    const servers = (data[key] ??= {});
    delete servers[OLD_NAME];
    servers[NAME] = { ...extra, ...serverEntry() };
    for (const [name, entry] of Object.entries(servers)) {
      const isBlender = /blender/i.test(`${name} ${entry?.command ?? ""} ${(entry?.args ?? []).join(" ")}`);
      if (name === NAME || !isBlender || !entry?.command) continue;
      if (isWrapped(entry)) { // from an earlier version, whose files have moved
        servers[name] = { ...entry, command: slash(venvPython), args: [script("tool_locks.py"), ...entry.args.slice(1)] };
        continue;
      }
      servers[name] = { ...entry, command: slash(venvPython), args: [script("tool_locks.py"), "--wrap", "blender_3d", "--", entry.command, ...(entry.args ?? [])] };
    }
  };
}

function removeServers(key) {
  return (data) => {
    for (const [name, entry] of Object.entries(data[key] ?? {})) {
      if (name === NAME || name === OLD_NAME) delete data[key][name];
      else if (isWrapped(entry)) {
        const [command, ...args] = entry.args.slice(entry.args.indexOf("--") + 1);
        data[key][name] = { ...entry, command, args };
      }
    }
  };
}

/** Claude Code keeps its own settings file busy, so its servers are read from it but only changed through its own command. */
function rewrapClaude(change) {
  let before;
  try {
    before = readJson(home(".claude.json")).mcpServers ?? {};
  } catch {
    return;
  }
  const after = { mcpServers: structuredClone(before) };
  change(after);
  for (const [name, entry] of Object.entries(after.mcpServers)) {
    if (name === NAME || name === OLD_NAME || !before[name] || JSON.stringify(entry) === JSON.stringify(before[name])) continue;
    if (dryRun) { console.log(`    would change the lock on the ${name} server`); continue; }
    run("claude", ["mcp", "remove", "--scope", "user", name], { shell: isWindows });
    const json = JSON.stringify(entry);
    const added = run("claude", ["mcp", "add-json", "--scope", "user", name, isWindows ? `"${json.replaceAll('"', '\\"')}"` : json], { shell: isWindows });
    if (added.status !== 0) throw new Error(`could not update the ${name} server. Add it again with: claude mcp add-json --scope user ${name} '${JSON.stringify(before[name])}'`);
  }
}

/** Someone may have pasted our entry into a file with comments, which we can't rewrite but can recognise. */
const hasServer = (file) => fs.existsSync(file) && /\/\/|\/\*/.test(fs.readFileSync(file, "utf8").replaceAll("://", "")) && fs.readFileSync(file, "utf8").includes(`"${NAME}"`);

/** Without the server nothing could ever open the lock, so an app gets both or neither. */
function mustAddServers(file, key, extra) {
  if (hasServer(file)) return;
  if (!editJson(file, addServers(key, extra), true)) throw new Error("its MCP settings file needs you, see below. After that, run install again.");
}

// ------------------------------------------------------------------ hooks

const ours = (value) => JSON.stringify(value).includes(".anti-slop-studio");
const quote = (p) => `"${p}"`;
const hookCommand = (file, app = "") => `${quote(slash(venvPython))} ${quote(script(file))} --hook${app && ` ${app}`}`;
const MESSAGE = "interceptor.py";
const LOCK = "tool_locks.py";

function addHooks(entries) {
  return (data) => {
    removeHooks(data);
    const hooks = (data.hooks ??= {});
    for (const [event, entry] of Object.entries(entries)) (hooks[event] ??= []).push(entry);
  };
}

function removeHooks(data) {
  for (const [event, list] of Object.entries(data.hooks ?? {})) {
    if (!Array.isArray(list)) continue;
    data.hooks[event] = list.filter((entry) => !ours(entry));
    if (!data.hooks[event].length) delete data.hooks[event];
  }
  if (data.hooks && !Object.keys(data.hooks).length) delete data.hooks;
}

const nested = (file, app) => ({ hooks: [{ type: "command", command: hookCommand(file, app) }] });
const claudeStyle = (app) => ({ SessionStart: nested(MESSAGE, app), UserPromptSubmit: nested(MESSAGE, app), PreToolUse: nested(LOCK),
  PostToolUse: { matcher: "mcp__.*", ...nested(MESSAGE, app) }, Stop: nested(MESSAGE, app) });
const bothShells = (file) => ({ command: hookCommand(file), powershell: `& ${hookCommand(file)}` });

// ------------------------------------------------------------------- apps

const vscodeUser = path.join(appData, "Code", "User");
const codexHome = process.env.CODEX_HOME || home(".codex");
const copilotHome = process.env.COPILOT_HOME || home(".copilot");
const files = {
  claudeSettings: home(".claude", "settings.json"),
  claudeDesktop: path.join(appData, "Claude", "claude_desktop_config.json"),
  cursorMcp: home(".cursor", "mcp.json"),
  cursorHooks: home(".cursor", "hooks.json"),
  windsurfMcp: home(".codeium", "windsurf", "mcp_config.json"),
  windsurfHooks: home(".codeium", "windsurf", "hooks.json"),
  devinMcp: path.join(devinConfig, "mcp_config.json"),
  devinHooks: path.join(devinConfig, "config.json"),
  devinRule: home(".devin", "rules", "anti-slop-studio.md"),
  vscodeMcp: path.join(vscodeUser, "mcp.json"),
  codexHooks: path.join(codexHome, "hooks.json"),
  copilotHooks: path.join(copilotHome, "hooks", "anti-slop-studio.json"),
};
const hasClaude = () => run("claude", ["--version"], { shell: isWindows }).status === 0;
const codex = (...args) => run("codex", isWindows ? args.map((a) => (/[\s"]/.test(a) ? quote(a) : a)) : args, { shell: isWindows });
const hasCodex = () => codex("--version").status === 0;
const windsurfFile = () => (fs.existsSync(path.dirname(files.windsurfMcp)) ? files.windsurfMcp : files.devinMcp);

const APPS = {
  "claude-code": {
    title: "Claude Code",
    found: hasClaude,
    install() {
      if (!hasClaude()) throw new Error("The claude command was not found.");
      if (dryRun) console.log("    would run claude mcp add --scope user anti-slop-studio");
      else {
        for (const name of [NAME, OLD_NAME]) run("claude", ["mcp", "remove", "--scope", "user", name], { shell: isWindows });
        const { command, args } = serverEntry();
        const parts = isWindows ? [quote(command), ...args.map(quote)] : [command, ...args];
        const added = run("claude", ["mcp", "add", "--scope", "user", NAME, "--", ...parts], { shell: isWindows });
        if (added.status !== 0) throw new Error(`claude mcp add failed: ${(added.stderr || added.stdout).trim()}`);
      }
      rewrapClaude(addServers("mcpServers"));
      editJson(files.claudeSettings, addHooks(claudeStyle()), true);
      return "every message is read, and tools are blocked";
    },
    uninstall() {
      if (hasClaude()) {
        if (!dryRun) for (const name of [NAME, OLD_NAME]) run("claude", ["mcp", "remove", "--scope", "user", name], { shell: isWindows });
        rewrapClaude(removeServers("mcpServers"));
      }
      editJson(files.claudeSettings, removeHooks);
    },
    connected: () => ours(readJson(files.claudeSettings)),
  },
  codex: {
    title: "OpenAI Codex",
    found: hasCodex,
    install() {
      if (!hasCodex()) throw new Error("The codex command was not found.");
      if (dryRun) console.log(`    would run codex mcp add ${NAME}`);
      else { // Codex keeps its settings in TOML, so its own command changes them
        const { command, args } = serverEntry();
        const added = codex("mcp", "add", NAME, "--", command, ...args);
        if (added.status !== 0) throw new Error(`codex mcp add failed: ${(added.stderr || added.stdout).trim()}`);
      }
      editJson(files.codexHooks, addHooks(claudeStyle("codex")), true);
      notes.push("Codex asks you to approve new hooks before it runs them. Open Codex, type /hooks and trust the anti-slop-studio ones. Until then nothing is locked there.");
      return "every message is read, and tools are blocked, once you trust the hooks";
    },
    uninstall() {
      if (hasCodex() && !dryRun) codex("mcp", "remove", NAME);
      if (fs.existsSync(files.codexHooks)) editJson(files.codexHooks, removeHooks);
    },
    connected: () => fs.existsSync(files.codexHooks) && ours(readJson(files.codexHooks)),
  },
  "claude-desktop": {
    title: "Claude Desktop",
    found: () => fs.existsSync(path.dirname(files.claudeDesktop)),
    install() {
      mustAddServers(files.claudeDesktop, "mcpServers");
      return "the AI is told to start here, and a Blender server is locked if you have one";
    },
    uninstall: () => editJson(files.claudeDesktop, removeServers("mcpServers")),
    connected: () => NAME in (readJson(files.claudeDesktop).mcpServers ?? {}),
  },
  cursor: {
    title: "Cursor",
    found: () => fs.existsSync(home(".cursor")),
    install() {
      mustAddServers(files.cursorMcp, "mcpServers");
      editJson(files.cursorHooks, (data) => {
        data.version ??= 1;
        addHooks({
          sessionStart: { command: hookCommand(MESSAGE) },
          beforeSubmitPrompt: { command: hookCommand(MESSAGE) },
          preToolUse: { command: hookCommand(LOCK) },
          beforeMCPExecution: { command: hookCommand(LOCK) },
          stop: { command: hookCommand(MESSAGE), loop_limit: 3 },
        })(data);
      }, true);
      return "every message is read, and tools are blocked";
    },
    uninstall() {
      editJson(files.cursorMcp, removeServers("mcpServers"));
      editJson(files.cursorHooks, removeHooks);
    },
    connected: () => NAME in (readJson(files.cursorMcp).mcpServers ?? {}),
  },
  windsurf: {
    title: "Windsurf (Devin Desktop)",
    found: () => fs.existsSync(path.dirname(files.windsurfMcp)) || fs.existsSync(devinConfig),
    install() {
      mustAddServers(windsurfFile(), "mcpServers");
      editJson(files.devinHooks, addHooks(claudeStyle()), true);
      if (fs.existsSync(path.dirname(files.windsurfHooks))) {
        editJson(files.windsurfHooks, addHooks({
          pre_user_prompt: bothShells(MESSAGE), pre_mcp_tool_use: bothShells(LOCK), pre_run_command: bothShells(LOCK), pre_write_code: bothShells(LOCK),
        }), true);
      }
      write(files.devinRule, `---\ntrigger: always_on\n---\n\n${RULE}\n`);
      return "every message is read, and tools are blocked";
    },
    uninstall() {
      for (const file of [files.windsurfMcp, files.devinMcp]) if (fs.existsSync(file)) editJson(file, removeServers("mcpServers"));
      for (const file of [files.devinHooks, files.windsurfHooks]) if (fs.existsSync(file)) editJson(file, removeHooks);
      if (!dryRun) fs.rmSync(files.devinRule, { force: true });
    },
    connected: () => NAME in (readJson(windsurfFile()).mcpServers ?? {}),
  },
  vscode: {
    title: "VS Code (Copilot)",
    found: () => fs.existsSync(vscodeUser),
    install() {
      mustAddServers(files.vscodeMcp, "servers", { type: "stdio" });
      const entry = (file) => [{ type: "command", bash: hookCommand(file), powershell: `& ${hookCommand(file)}`, timeoutSec: 20 }];
      write(files.copilotHooks, JSON.stringify({
        version: 1, hooks: { SessionStart: entry(MESSAGE), UserPromptSubmit: entry(MESSAGE), PreToolUse: entry(LOCK), Stop: entry(MESSAGE) },
      }, null, 2) + "\n");
      return "every message is read, and tools are blocked (Copilot hooks are still a preview feature)";
    },
    uninstall() {
      if (fs.existsSync(files.vscodeMcp)) editJson(files.vscodeMcp, removeServers("servers"));
      if (!dryRun) fs.rmSync(files.copilotHooks, { force: true });
    },
    connected: () => NAME in (readJson(files.vscodeMcp).servers ?? {}),
  },
};

// ------------------------------------------------------------------ rules

function editRules(add) {
  const file = path.resolve("AGENTS.md");
  const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  const start = text.indexOf(RULE_START);
  const end = text.indexOf(RULE_END);
  if (!add && start < 0) return;
  let rest = start >= 0 && end > start ? text.slice(0, start) + text.slice(end + RULE_END.length) : text;
  rest = rest.trim();
  const result = add ? `${rest ? rest + "\n\n" : ""}${RULE_START}\n${RULE}\n${RULE_END}\n` : rest && rest + "\n";
  if (dryRun) return console.log(`    would ${add ? "add the rule to" : "remove the rule from"} ${file}`);
  if (result) fs.writeFileSync(file, result);
  else fs.rmSync(file);
}

// --------------------------------------------------------------- commands

/** Start the server the way an app would and ask it for its tools. */
function handshake() {
  return new Promise((resolve) => {
    const child = spawn(venvPython, [path.join(APP, "mcp_server", "server.py")], { stdio: ["pipe", "pipe", "ignore"] });
    const done = (value) => { clearTimeout(timer); child.kill(); resolve(value); };
    const timer = setTimeout(() => done(null), 30000);
    child.on("error", () => done(null));
    child.on("exit", () => done(null));
    child.stdin.on("error", () => {});
    let buffer = "";
    child.stdout.on("data", (chunk) => {
      buffer += chunk;
      for (const line of buffer.split("\n").slice(0, -1)) {
        try {
          const message = JSON.parse(line);
          if (message.id === 2) done(message.result.tools.map((t) => t.name));
        } catch { /* wait for more */ }
      }
    });
    const send = (m) => child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...m }) + "\n");
    send({ id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "installer", version: "1" } } });
    send({ method: "notifications/initialized" });
    send({ id: 2, method: "tools/list" });
  });
}

const CRITIC_FILE = path.join(HOME, "critic.env");
const CRITIC_TEMPLATE = `# The separate critic and the vision check. Fill in ONE of these, then save. Keep this file private.
# If it stays empty, a new Claude Code process with no memory is used, or a new Codex process if only Codex is installed.
# To use your ChatGPT plan through Codex even when Claude Code is there too: STUDIO_CRITIC=codex
# Your drafts are sent to the provider you choose, and use your own credit or plan.

#STUDIO_CRITIC=codex
#ANTHROPIC_API_KEY=
#OPENAI_API_KEY=
#STUDIO_CRITIC_MODEL=
`;

/** Which critic will be used? Returns { ready, text }. */
function critic() {
  const result = run(venvPython, [path.join(APP, "layer5_ruthless_critic", "rejection_loop.py"), "--check"]);
  return { ready: result.status === 0, text: (result.stdout || result.stderr || "").trim() };
}

function chosen(options) {
  if (!options.apps) return Object.keys(APPS).filter((id) => APPS[id].found());
  const unknown = options.apps.filter((id) => !APPS[id]);
  if (unknown.length) throw new Error(`Unknown app: ${unknown.join(", ")}. Choose from ${Object.keys(APPS).join(", ")}.`);
  return options.apps;
}

async function install(options) {
  const apps = chosen(options);
  if (!apps.length) throw new Error("No supported app was found. Name one with --apps, for example --apps cursor.");
  if (!dryRun) {
    console.log("Preparing the engine. This can take a minute the first time.");
    setup();
    if (options.web) setupWeb();
    const tools = await handshake();
    if (!tools?.includes("start_studio_pipeline")) throw new Error("The studio server did not start, so no app was changed.");
    if (!fs.existsSync(CRITIC_FILE)) fs.writeFileSync(CRITIC_FILE, CRITIC_TEMPLATE, { mode: 0o600 });
  }
  let failed = false;
  for (const id of apps) {
    console.log(`  ${APPS[id].title}`);
    try {
      const result = APPS[id].install();
      console.log(dryRun ? "" : `    connected: ${result}`);
    } catch (error) {
      failed = true;
      console.log(`    NOT connected: ${error.message}`);
    }
  }
  if (options.rules) editRules(true);
  if (!dryRun) {
    console.log(hasWeb() ? "\nWeb page check: installed" : "\nWeb page check: not installed. Add it with: install --web");
    const { ready, text } = critic();
    if (ready) console.log(`\n${text}`);
    else notes.push(`${text}\nUntil then the studio can plan and test, but it can't approve anything.`);
  }
  for (const note of notes) console.log(`\nNeeds you: ${note}`);
  if (!dryRun) console.log(`\nRestart the connected apps to finish. Your old settings are saved beside each file as *.before-anti-slop.\nTo undo everything: ${RUN} uninstall`);
  return failed || notes.length ? 1 : 0;
}

function uninstall(options) {
  for (const id of options.apps ? chosen(options) : Object.keys(APPS)) {
    const app = APPS[id];
    try {
      if (!app.found()) continue;
      app.uninstall();
      console.log(`  ${app.title}: disconnected`);
    } catch (error) {
      console.log(`  ${app.title}: ${error.message}`);
    }
  }
  editRules(false);
  for (const note of notes) console.log(`\nNeeds you: ${note}`);
  if (!options.apps && !dryRun && !notes.length) {
    fs.rmSync(APP, { recursive: true, force: true });
    fs.rmSync(VENV, { recursive: true, force: true });
    console.log(`Engine removed. Job files, your creator memory and critic.env are still in ${HOME}.`);
  }
  return notes.length ? 1 : 0;
}

async function status() {
  for (const app of Object.values(APPS)) {
    let state = "not on this computer";
    try {
      if (app.found()) state = app.connected() ? "connected" : "not connected";
    } catch (error) {
      state = `can't read ${error.message}`;
    }
    console.log(`  ${app.title}: ${state}`);
  }
  const tools = fs.existsSync(venvPython) ? await handshake() : null;
  console.log(tools ? `  Server: works, ${tools.length} tools` : "  Server: not installed or not starting");
  if (tools) console.log(`  Web page check: ${hasWeb() ? "installed" : "not installed (install --web)"}\n  ${critic().text}`);
  return tools ? 0 : 1;
}

async function main(argv) {
  const [command, ...rest] = argv;
  if (command === "learn-youtube") {
    setup();
    return learnYouTube(rest);
  }
  const options = { rules: false, web: false, apps: null };
  for (let i = 0; i < rest.length; i++) {
    if (rest[i] === "--dry-run") dryRun = true;
    else if (rest[i] === "--rules") options.rules = true;
    else if (rest[i] === "--web") options.web = true;
    else if (rest[i] === "--apps" && rest[i + 1]) options.apps = rest[++i].split(",").map((s) => s.trim()).filter(Boolean);
    else throw new Error(`Unknown option: ${rest[i]}\n\n${HELP}`);
  }
  if (command === "install") return install(options);
  if (command === "uninstall") return uninstall(options);
  if (command === "status") return status();
  if (command === "setup") {
    setup();
    if (options.web) setupWeb();
    console.log("Engine ready.");
    return 0;
  }
  console.log(HELP);
  return command && !["help", "--help", "-h"].includes(command) ? 2 : 0;
}

main(process.argv.slice(2)).then((code) => { process.exitCode = code; }, (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
