# Anti-Slop Studio OS

An MCP server that makes an AI plan, check and defend creative work before you see it. It covers three kinds of work: **video edits**, **Blender and 3D**, and **spoken scripts**.

The AI can't go straight from your message to a render. It passes five layers first:

| Layer | What happens |
|---|---|
| 1. Psychology | Reads tone and subtext, and lists what the AI must look at or listen to |
| 2. Veteran vaults | Loads the rulebook for the topic: rules, limits and a ban-list |
| 3. Blueprint gate | The AI gives a `human_reason` for every cut, object and paragraph. Making tools stay locked until it passes |
| 4. Sandboxes | Renders the scene, watches the edit or times the script, then sends the pictures to a vision model with fixed questions |
| 5. Ruthless critic | A separate AI with no memory of the work judges it. Weak work goes back for up to 5 re-dos |

If a draft still fails after 5 re-dos, you get it with a plain list of what is wrong. It is never quietly passed.

## The three laws

These are enforced by code in Port 1 and Port 2, not by asking the AI nicely.

**1. The Why-Gate** ([`why_gate.py`](layer3_blueprint_gate/why_gate.py))

- Every video cut, 3D object and script paragraph needs its own `human_reason`: what a person feels or understands there that they would miss without it.
- A missing, vague or copied reason raises `WhyGateError`. Nothing can be made until it is fixed.
- The finished work is compared with the plan. A cut, object or paragraph that has no reason is rejected, even if it looks fine.

**2. Eyes and ears** ([`loopback.py`](layer4_sandboxes/loopback.py))

- **Video:** one frame for every second, the first frame after each cut, and a drawing of the sound wave. Videos over two minutes use wider steps, and the report says so.
- **Blender file:** the shot, a turnaround with a ground-level view, and silhouettes. Objects that sink through the floor are measured and rejected.
- **Live Blender:** after every change, the lock takes a viewport picture and sends it back to the AI with the questions.
- A vision model must answer each question with evidence: *Is anything clipping through the floor? Is the screen cluttered? Does any pause feel awkward?* Any "yes" sends the work back.

**3. A critic with zero memory** ([`rejection_loop.py`](layer5_ruthless_critic/rejection_loop.py))

- Every verdict is a new, separate call. The critic gets the request, who is watching, the measurements and the draft.
- It never gets the `human_reason`s, the plan, the maker's notes, the number of re-dos or earlier verdicts.
- The maker can't write its own verdict. If no separate critic is set up, nothing can be approved.

## Three ways to connect it

| How you use AI | Port | Start with |
|---|---|---|
| Claude, Cursor, Windsurf (Devin Desktop), VS Code | [1. One-command MCP install](#port-1-desktop-and-coding-ais) | `npx github:fearlessgrowth300-coder/anti-slop-studio-os install` |
| Your own app or automation, with any model | [2. Python or Node SDK](#port-2-your-own-apps) | `pip install git+https://github.com/fearlessgrowth300-coder/anti-slop-studio-os` |
| Custom GPTs, Claude Projects, agents with skills | [3. SKILL.md and knowledge vault](#port-3-web-chatbots-and-skills) | [Download the zip](connection_ports/web_skill/anti-slop-studio-skill.zip) |

All three use the same rulebooks, blueprint form and critic.

## Port 1: desktop and coding AIs

You need [Node.js](https://nodejs.org) 18 or newer, git, and Python 3.11 or newer.

```bash
npx github:fearlessgrowth300-coder/anti-slop-studio-os install
```

This finds the apps on your computer, prepares the engine in `~/.anti-slop-studio`, connects each app, and puts the lock in front of any Blender MCP server you already have. Restart the apps afterwards. Useful options:

```bash
... install --dry-run             # show what would change, and change nothing
... install --apps cursor,vscode  # only these apps
... install --rules               # also add the standing rule to AGENTS.md in this folder
... status
... uninstall                     # put everything back
```

Your old settings are saved beside each file as `*.before-anti-slop`. A settings file with comments in it is never rewritten. You get the lines to paste instead.

**What happens on each message**

| App | Your message is read before the AI sees it | The AI gets the job details automatically | Tools are blocked until the blueprint passes |
|---|---|---|---|
| Claude Code | Yes | Yes | Yes |
| Windsurf (Devin Desktop) | Yes | Yes in the Devin agent. The older Cascade agent relies on the standing rule | Yes |
| Cursor | Yes | No. A session note tells it to call `start_studio_pipeline` first | Yes |
| VS Code (Copilot) | Yes | No. The server tells it to call `start_studio_pipeline` first | Yes. Copilot hooks are a preview feature |
| Claude Desktop | No. It has no message hooks | No. The server tells it to call `start_studio_pipeline` first | Only servers behind the lock, such as Blender |

"Blocked" covers Blender and video tools, `blender` and `ffmpeg` commands, Blender Python files, and script files during a script job. It is a guardrail against lazy work, not a security boundary. An AI with a full shell could get around it, for example by starting ffmpeg from inside another program.

To lock another server yourself, put this in front of its command:

```bash
python ~/.anti-slop-studio/app/mcp-server/tool_locks.py --wrap video_editing -- your-video-server
```

**OpenAI Agents SDK, or manual setup:** clone the repo, run `pip install -r requirements.txt`, then `python mcp-server/interceptor.py --print-config openai-agents`. It also prints setup for `claude-code`, `claude-desktop` and `cursor`.

## Port 2: your own apps

### Python

```bash
pip install git+https://github.com/fearlessgrowth300-coder/anti-slop-studio-os
```

```python
from anti_slop_os import Studio
studio = Studio.claude()      # or Studio.openai("model-name"), or Studio.local("llama3")
print(studio.run("Write a 30-second TikTok script about my landlord").text)
```

Agent A plans, Agent B builds, the eyes look at the result, and Agent C judges it cold. Each is a separate call. A creative message goes through the full loop. Anything else gets a normal answer.

```python
result = studio.run("...")
result.passed       # False if it still has problems after every re-do
result.problems     # what is still wrong
result.redos, result.scores, result.assumptions, result.blueprint
```

Any model works, because a model is only a function:

```python
studio = Studio(my_model, critic=another_model, eyes=a_vision_model)   # each is f(system, prompt, image_paths) -> text
```

Your function must start a new conversation on every call. If it keeps a chat history, the critic isn't cold.

**3D and video** need a real file to look at, so pass a `render` function that turns the draft into a `.blend` or a video. One for Blender is included. It runs code written by the AI on your computer, so use a container if you don't trust that.

```python
from anti_slop_os import Studio, render_in_blender
studio = Studio.claude(render=render_in_blender)
```

**LangGraph:** `pip install langgraph`, then `studio.graph()` returns the same agents as a compiled graph.

```python
studio.graph().invoke({"message": "Write a 30-second script about rent"})["result"]
```

### Node.js

```bash
npm install github:fearlessgrowth300-coder/anti-slop-studio-os
npx anti-slop-os setup        # once, prepares the Python engine
```

```js
import { Studio } from "anti-slop-os";
const studio = Studio.claude();      // or Studio.openai({ model }), or Studio.local({ model })
console.log((await studio.run("Write a 30-second TikTok script about my landlord")).text);
```

**Cost:** one creative message uses at least three model calls, and up to about 16 for a script if every plan and draft is rejected. 3D and video can use about 22, because each draft is also looked at. Lower it with `max_redos` in Python or `maxRedos` in Node. `claude` and `openai` use your own API key.

## Port 3: web chatbots and skills

| Where | What to do |
|---|---|
| **Claude skills** | Upload [`anti-slop-studio-skill.zip`](connection_ports/web_skill/anti-slop-studio-skill.zip) |
| **Claude Projects, Custom GPTs** | Paste [`PROJECT_INSTRUCTIONS.md`](connection_ports/web_skill/PROJECT_INSTRUCTIONS.md) into the instructions. Unzip the skill and upload its files as knowledge |
| **Open-source agents that read SKILL.md** | Clone this repo into the agent's skills folder. `SKILL.md` is at the top level |

The AI then shows a `<Blueprint>` and a `<Critic_Score>` before the final work. Plain questions get a plain answer.

This port is instructions only. Nothing outside the chat can stop the AI from skipping a step. Unless it can start a sub-agent, the same AI also plays the critic, and it has to label that a self-review. Use Port 1 or 2 when the three laws have to be enforced.

After you change a rulebook, rebuild the zip with `python connection_ports/web_skill/build_skill.py`.

## Extra tools

- **ffmpeg**, for checking videos
- **Blender 4.2 or newer**, for checking 3D. If it isn't found, set `STUDIO_BLENDER` to its full path

## Set up the critic

This is for Port 1. The same choice is used for the vision check. The first one that is available is used:

| Critic | What it needs |
|---|---|
| `anthropic` | `ANTHROPIC_API_KEY`. `STUDIO_CRITIC_MODEL` is optional |
| `openai` | `OPENAI_API_KEY` and `STUDIO_CRITIC_MODEL`, a model that can see images. `OPENAI_BASE_URL` works for compatible services |
| `claude` | Claude Code, installed and signed in. Each review is a new process with no tools, settings, history or memory |

Put the settings in `~/.anti-slop-studio/critic.env`, which the installer creates. That file is read by every app. To see which critic will be used, run `... status`.

Set `STUDIO_CRITIC` to force one. Two more are possible: `command` runs your own program from `STUDIO_CRITIC_CMD`, and `host` lets the app review its own work. `host` breaks law 3, so it is never chosen for you, and the result is labelled as a self-review.

Each review sends the draft to that provider and uses your credit or plan. 3D and video use two calls per draft: one to look, one to judge.

## Your controls

```bash
python ~/.anti-slop-studio/app/mcp-server/tool_locks.py --status    # what is open and what is locked
python ~/.anti-slop-studio/app/mcp-server/tool_locks.py --off       # switch the studio off
python ~/.anti-slop-studio/app/mcp-server/tool_locks.py --on
python ~/.anti-slop-studio/app/mcp-server/tool_locks.py --reset     # forget the current job
```

Claude Code keeps one job per project. For it, run these with `CLAUDE_PROJECT_DIR` set to your project folder. The other apps share one job between them, so finish or reset one before you start a different one in another app.

## Use the sandboxes on their own

```bash
python layer4_sandboxes/script_read_aloud.py script.txt --target-seconds 30
python layer4_sandboxes/video_playback_sim.py draft.mp4 --out check/ --aspect 9:16
python layer4_sandboxes/blender_render_check.py scene.blend --out check/ --subject Hero
```

They exit with 0 when clean, 1 when something failed, and 2 when nothing could be checked.

## Make it yours

The rulebooks are plain JSON in `layer2_veteran_vaults/`. Change a rule, a limit or a banned phrase and it applies to the next request. The numbers are starting defaults, not scientific laws.

## Limits

- Script timing and drop-off points are estimates from the text, in English only. They are not audience data.
- The Why-Gate catches empty and copied reasons. A reason can still be specific and wrong, which is the critic's job to notice.
- The AI sees still frames and a picture of the sound. It doesn't hear anything or see motion. Silence, loudness and movement are measured.
- Cuts between two very similar shots can go undetected. A planned cut that wasn't found is reported as a warning.
- Floor clipping is measured against the largest flat, level surface. On uneven ground, only the vision model checks it.
- Tone signals are found by pattern matching. They are hints for the AI to check.

## Files

```
anti-slop-studio-os/
├── SKILL.md                     # Port 3: drop-in skill
├── state_machine.json           # Port 3: master state machine
├── connection_ports/
│   ├── mcp_installer/           # Port 1: one-command install for desktop and coding AIs
│   ├── sdk/python/, sdk/node/   # Port 2: wrap any model
│   └── web_skill/               # Port 3: project instructions and the zip to upload
├── mcp-server/
│   ├── interceptor.py           # MCP server, message hook and setup printer
│   └── tool_locks.py            # Blueprint gate, tool lock and --wrap
├── layer1_psychology/
│   ├── attention_model.md
│   └── subtext_scanner.py
├── layer2_veteran_vaults/
│   ├── video_editing_pro.json
│   ├── blender_3d_game.json
│   └── viral_script_pro.json
├── layer3_blueprint_gate/
│   ├── blueprint_schema.json
│   └── why_gate.py              # Law 1
├── layer4_sandboxes/
│   ├── loopback.py              # Law 2
│   ├── blender_render_check.py
│   ├── video_playback_sim.py
│   └── script_read_aloud.py
└── layer5_ruthless_critic/
    ├── director_persona.md
    └── rejection_loop.py        # Law 3
```
