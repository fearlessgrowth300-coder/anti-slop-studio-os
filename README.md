# Anti-Slop Studio OS

An MCP server that makes an AI plan, check and defend creative work before you see it. It covers three kinds of work: **video edits**, **Blender and 3D**, and **spoken scripts**.

The AI can't go straight from your message to a render. It passes five layers first:

| Layer | What happens |
|---|---|
| 1. Psychology | Reads tone and subtext, and lists what the AI must look at or listen to |
| 2. Veteran vaults | Loads the rulebook for the topic: rules, limits and a ban-list |
| 3. Blueprint gate | The AI fills in a strict form that gives the reason for every move. Making tools stay locked until it passes |
| 4. Sandboxes | Renders the scene, watches the edit or times the script, and returns measurements and pictures |
| 5. Ruthless critic | A rival AI judges the draft. Weak work goes back for up to 5 re-dos |

If a draft still fails after 5 re-dos, you get it with a plain list of what is wrong. It is never quietly passed.

## Install

You need Python 3.11 or newer.

```bash
git clone https://github.com/fearlessgrowth300-coder/anti-slop-studio-os
cd anti-slop-studio-os
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Install these only if you use them:

- **ffmpeg**, for checking videos
- **Blender 4.2 or newer**, for checking 3D. If it isn't found, set `STUDIO_BLENDER` to its full path

## Connect it to your app

This prints the exact setup for your computer, with the right paths filled in:

```bash
python mcp-server/interceptor.py --print-config claude-code
python mcp-server/interceptor.py --print-config claude-desktop
python mcp-server/interceptor.py --print-config cursor
python mcp-server/interceptor.py --print-config openai-agents
```

Then ask for something: *"Make a 20-second reel from this footage. Not cringe."*

## What is really enforced

MCP servers can't see your messages. They only see the tool calls an AI chooses to make. So how strict the lock is depends on the app:

| App | Every message is caught | Tools are blocked |
|---|---|---|
| Claude Code, with the hooks | Yes | Yes: MCP tools, `blender` and `ffmpeg` commands, and script files |
| Claude Desktop, Cursor, OpenAI Agents | No. The server tells the AI to start here, and the AI can ignore it | Yes, for any MCP server you put behind `--wrap` |

`--wrap` puts the lock in front of another MCP server, so locked calls never reach it:

```bash
python mcp-server/tool_locks.py --wrap blender_3d -- uvx blender-mcp
python mcp-server/tool_locks.py --wrap video_editing -- your-video-server
```

This is a guardrail against lazy work, not a security boundary. An AI with a full shell could get around it, for example by starting ffmpeg from inside another program.

## Choose the critic

By default your own app runs the critic in a fresh sub-agent. For a separate AI, set these in the MCP server's environment:

| `STUDIO_CRITIC` | Also needs | Note |
|---|---|---|
| `host` (default) | nothing | No extra cost, but not fully independent |
| `anthropic` | `ANTHROPIC_API_KEY` | `STUDIO_CRITIC_MODEL` is optional |
| `openai` | `OPENAI_API_KEY`, `STUDIO_CRITIC_MODEL` | `OPENAI_BASE_URL` works for compatible services |
| `command` | `STUDIO_CRITIC_CMD` | Any program that reads the packet on stdin and prints the JSON |

`anthropic` and `openai` send your draft to that provider and use your API credit.

## Your controls

```bash
python mcp-server/tool_locks.py --status    # what is open and what is locked
python mcp-server/tool_locks.py --off       # switch the studio off
python mcp-server/tool_locks.py --on
python mcp-server/tool_locks.py --reset     # forget the current job
```

Jobs are stored per project in `~/.anti-slop-studio`. In Claude Code, run these with `CLAUDE_PROJECT_DIR` set to your project folder, so they reach that project's job. In the other apps, all chats share one job unless you give each a different `STUDIO_PROJECT`.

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
- The critic sees still frames, not motion. Timing and movement come from measurements.
- Tone signals are found by pattern matching. They are hints for the AI to check.

## Files

```
anti-slop-studio-os/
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
│   └── blueprint_schema.json
├── layer4_sandboxes/
│   ├── blender_render_check.py
│   ├── video_playback_sim.py
│   └── script_read_aloud.py
└── layer5_ruthless_critic/
    ├── director_persona.md
    └── rejection_loop.py
```
