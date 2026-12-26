// Finds Python, builds the private environment and says where things live.
// Shared by the installer and the Node SDK.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const PACKAGE_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
export const HOME = path.join(os.homedir(), ".anti-slop-studio");
export const APP = path.join(HOME, "app");
export const VENV = path.join(HOME, "venv");
export const isWindows = process.platform === "win32";
export const venvPython = path.join(VENV, isWindows ? "Scripts/python.exe" : "bin/python");

const PARTS = ["mcp_server", "experience", "direction_room", "layer0_creator_memory", "feedback_loop", "layer1_psychology", "veteran_vaults", "layer3_blueprint_gate", "layer4_sandboxes",
  "layer5_ruthless_critic", "SKILL.md", "state_machine.json", "PROJECT_INSTRUCTIONS.md"];

export function run(command, args, options = {}) {
  return spawnSync(command, args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], ...options });
}

function findPython() {
  const names = isWindows ? [["py", "-3"], ["python"], ["python3"]]
    : [["python3"], ["python3.14"], ["python3.13"], ["python3.12"], ["python3.11"], ["python"]];
  for (const [command, ...args] of names) {
    const found = run(command, [...args, "-c", "import sys, venv, ensurepip; print(sys.version_info >= (3, 11))"]);
    if (found.status === 0 && found.stdout.trim() === "True") return [command, ...args];
  }
  return null;
}

function must(result, what) {
  if (result.error || result.status !== 0) {
    throw new Error(`${what} failed.\n${(result.stderr || result.error?.message || "").trim().split("\n").slice(-6).join("\n")}`);
  }
}

/** Copy the studio to a permanent place (npx folders get deleted) and install its Python packages. */
export function setup() {
  fs.mkdirSync(HOME, { recursive: true });
  fs.rmSync(APP, { recursive: true, force: true });
  for (const part of PARTS) {
    fs.cpSync(path.join(PACKAGE_ROOT, part), path.join(APP, part), { recursive: true, filter: (f) => !f.includes("__pycache__") });
  }
  const requirements = path.join(APP, "mcp_server", "requirements.txt");
  const working = fs.existsSync(venvPython) && run(venvPython, ["-c", "import sys; sys.exit(sys.version_info < (3, 11))"]).status === 0;
  const python = working ? null : findPython();
  if (working || python) {
    if (!working) must(run(python[0], [...python.slice(1), "-m", "venv", "--clear", VENV]), "Creating the Python environment");
    if (run(venvPython, ["-m", "pip", "--version"]).status === 0) {
      must(run(venvPython, ["-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", requirements]), "Installing Python packages");
      return;
    }
  }
  if (run("uv", ["--version"]).status === 0) {
    if (!working) must(run("uv", ["venv", "--quiet", "--clear", "--python", "3.12", VENV]), "Creating the Python environment");
    must(run("uv", ["pip", "install", "--quiet", "--python", venvPython, "-r", requirements]), "Installing Python packages");
    return;
  }
  throw new Error("Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and run this again.");
}

/** The page check drives a real browser through Playwright. It uses your own Chrome or Edge, so no browser is downloaded. */
function addPackage(name, what) {
  const pip = run(venvPython, ["-m", "pip", "--version"]).status === 0;
  must(pip ? run(venvPython, ["-m", "pip", "install", "--quiet", "--disable-pip-version-check", name])
    : run("uv", ["pip", "install", "--quiet", "--python", venvPython, name]), what);
}

export const setupWeb = () => addPackage("playwright>=1.45,<2", "Installing the web page check");

/** Download part of YouTube-Commons, learn its statistics and delete it again. Runs in the open, so the progress can be seen. */
export function learnYouTube(options) {
  if (run(venvPython, ["-c", "import pyarrow.parquet"]).status !== 0) addPackage("pyarrow", "Installing the file reader");
  return spawnSync(venvPython, [path.join(APP, "experience", "commons.py"), ...options], { stdio: "inherit" }).status ?? 1;
}

export const hasWeb = () => run(venvPython, ["-c", "import playwright"]).status === 0;
