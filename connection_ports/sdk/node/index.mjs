// Port 2 for Node.js: planner, builder and critic around any model.
//
//   import { Studio } from "anti-slop-os";
//   const studio = Studio.claude();
//   console.log((await studio.run("Write a 30-second TikTok script about my landlord")).text);
//
// The checks run in the Python engine. Prepare it once, in your project: npx anti-slop-os setup
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { createInterface } from "node:readline";
import { PACKAGE_ROOT, venvPython } from "../../mcp_installer/runtime.mjs";

export class StudioError extends Error {
  name = "StudioError";
}

const mediaType = (file) => (file.endsWith(".png") ? "image/png" : "image/jpeg");
const base64 = (file) => fs.readFileSync(file).toString("base64");

async function post(url, headers, body) {
  const response = await fetch(url, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) });
  if (!response.ok) throw new StudioError(`The model API answered ${response.status}: ${(await response.text()).slice(0, 300)}`);
  return response.json();
}

function anthropic(model, apiKey) {
  return async ({ system, prompt, images }) => {
    const answer = await post("https://api.anthropic.com/v1/messages", { "x-api-key": apiKey, "anthropic-version": "2023-06-01" }, {
      model, max_tokens: 16000, ...(system && { system }),
      messages: [{ role: "user", content: [
        ...images.map((file) => ({ type: "image", source: { type: "base64", media_type: mediaType(file), data: base64(file) } })),
        { type: "text", text: prompt },
      ] }],
    });
    if (answer.stop_reason === "max_tokens") throw new StudioError("The model's answer was cut off because it was too long.");
    return answer.content.map((block) => block.text ?? "").join("");
  };
}

function openaiStyle(model, apiKey, baseUrl) {
  return async ({ system, prompt, images }) => {
    const content = images.length
      ? [{ type: "text", text: prompt }, ...images.map((file) => ({ type: "image_url", image_url: { url: `data:${mediaType(file)};base64,${base64(file)}` } }))]
      : prompt;
    const answer = await post(`${baseUrl.replace(/\/$/, "")}/chat/completions`, { authorization: `Bearer ${apiKey}` }, {
      model, messages: [...(system ? [{ role: "system", content: system }] : []), { role: "user", content }],
    });
    return answer.choices?.[0]?.message?.content ?? "";
  };
}

function need(value, name) {
  if (!value) throw new StudioError(`Set ${name}, or pass apiKey.`);
  return value;
}

export class Studio {
  /**
   * @param ask     async ({ system, prompt, images, role }) => text. Any model works, but send each call as a new conversation.
   * @param options critic: the same kind of function for the rival AI. eyes: the same for looking at pictures. render: async (draft, blueprint) => path, for 3D and video.
   *                maxRedos: default 5. passScore: default 9.0. memory: true for this computer's
   *                creator memory, or the path of a profile file. onEvent: (name, details) => void.
   */
  constructor(ask, { critic, eyes, render, maxRedos = 5, passScore, memory = false, onEvent } = {}) {
    if (typeof ask !== "function") throw new StudioError("Studio needs a function that calls your model.");
    Object.assign(this, { ask, critic: critic ?? ask, eyes: eyes ?? ask, render, maxRedos, passScore, memory, onEvent });
  }

  static claude({ model = "claude-opus-5-6", criticModel = model, apiKey = process.env.ANTHROPIC_API_KEY, ...options } = {}) {
    need(apiKey, "ANTHROPIC_API_KEY");
    return new Studio(anthropic(model, apiKey), { critic: anthropic(criticModel, apiKey), ...options });
  }

  static openai({ model, criticModel = model, apiKey = process.env.OPENAI_API_KEY, baseUrl = "https://api.openai.com/v1", ...options } = {}) {
    if (!model) throw new StudioError("Pass a model name.");
    need(apiKey, "OPENAI_API_KEY");
    return new Studio(openaiStyle(model, apiKey, baseUrl), { critic: openaiStyle(criticModel, apiKey, baseUrl), ...options });
  }

  /** Ollama by default. LM Studio, llama.cpp and vLLM work with their own baseUrl. */
  static local({ model, criticModel = model, baseUrl = "http://localhost:11434/v1", ...options } = {}) {
    if (!model) throw new StudioError("Pass a model name.");
    return new Studio(openaiStyle(model, "local", baseUrl), { critic: openaiStyle(criticModel, "local", baseUrl), ...options });
  }

  /** Answer one message. Returns { text, passed, problems, redos, scores, path, direction, blueprint, ... }. */
  run(message, { media = [], topics = null } = {}) {
    return this.#engine({ message, media, topics });
  }

  /**
   * After publishing: find where viewers leave and why. Send every new version under the same name.
   * curve: [[second, percent], ...] or the path of a YouTube Studio export. graphImage: a screenshot instead. graphRecording: a screen recording instead.
   */
  retention(piece, { curve = null, graphImage = null, graphRecording = null, video = null, transcript = null, seconds = null, views = null, whatChanged = "", folder = null } = {}) {
    return this.#engine({ retention: { piece, curve, graph_image: graphImage, graph_recording: graphRecording, video, transcript, seconds, views, what_changed: whatChanged, folder } });
  }

  #engine(job) {
    const python = process.env.ANTI_SLOP_PYTHON || venvPython;
    if (!fs.existsSync(python)) throw new StudioError("The engine isn't ready yet. Run this once in the project where you installed the package: npx anti-slop-os setup");
    const source = path.join(PACKAGE_ROOT, "connection_ports", "sdk", "python");
    const child = spawn(python, ["-m", "anti_slop_os.bridge"], {
      stdio: ["pipe", "pipe", "pipe"], env: { ...process.env, PYTHONPATH: source, PYTHONIOENCODING: "utf-8", PYTHONDONTWRITEBYTECODE: "1" },
    });
    const send = (data) => child.stdin.write(JSON.stringify(data) + "\n");
    let errors = "";
    child.stderr.on("data", (chunk) => { errors = (errors + chunk).slice(-2000); });
    child.stdin.on("error", () => {}); // the exit handler reports it

    return new Promise((resolve, reject) => {
      child.on("error", (error) => reject(new StudioError(`The engine did not start: ${error.message}`)));
      child.on("close", () => reject(new StudioError(`The engine stopped early.\n${errors.trim()}`))); // ignored once settled
      createInterface({ input: child.stdout }).on("line", async (line) => {
        const m = JSON.parse(line);
        if (m.type === "event") return this.onEvent?.(m.name, m.details);
        if (m.type === "error") return reject(new StudioError(m.message));
        if (m.type === "result") {
          if (job.retention) return resolve(m.value);
          const { used_studio: usedStudio, ...rest } = m.value;
          return resolve({ ...rest, usedStudio });
        }
        try {
          const value = m.type === "render" ? await this.render(m.draft, m.blueprint)
            : await ({ critic: this.critic, eyes: this.eyes }[m.role] ?? this.ask)({ system: m.system, prompt: m.prompt, images: m.images, role: m.role });
          send({ id: m.id, value: String(value ?? "") });
        } catch (error) {
          send({ id: m.id, error: error?.message || String(error) });
        }
      });
      send({ ...job, max_redos: this.maxRedos, pass_score: this.passScore ?? null, memory: this.memory, render: Boolean(this.render) });
    });
  }
}
