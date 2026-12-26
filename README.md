# Anti-Slop Studio OS

An MCP server that makes an AI think, choose, plan, check and defend creative work before you see it, and learn from how real viewers react afterwards. It covers six kinds of work: **video edits**, **motion graphics**, **scripts**, **Blender and 3D**, **web pages and apps**, and **marketing** (ads, emails, sales copy).

The AI can't go straight from your message to a render. It has to go through five gates and the direction room, in order:

| Gate | Tool | What opens it |
|---|---|---|
| 0. Creator memory | `start_studio_pipeline` | Reads your exact message, and loads your brand, past mistakes and proven winners |
| 1. Human psychology | `gate_1_human_psychology` | The subtext, the 3-second hook and the boredom risks, each specific to your request |
| 2. Veteran vault | `gate_2_load_veteran_vault` | The rulebook and the decision playbook for every topic of the job are loaded |
| **The direction room** | `choose_direction` | Three different ideas are played through second by second, and a separate director picks one |
| 3. Blueprint | `gate_3_lock_blueprint` | A `human_reason` for every cut, graphic, object, paragraph and page section. **The making tools unlock here** |
| 4. Sensory sandbox | `gate_4_sensory_sandbox` | The draft itself is measured, compared with the plan, and looked at by a vision model |
| 5. Ruthless critic | `gate_5_ruthless_critic` | A separate AI with no memory of the work gives it at least **9.0** |

A failed draft goes back for up to 5 re-dos, and only the flagged steps may change. If it still fails, you get it with its real score and a plain list of what is wrong. It is never quietly passed.

`check_tool_unlock_status` shows the current gate, `start_new_studio_session` goes back to gate 0, and `get_review_result` collects a slow check.

After you publish, `retention_doctor` takes the audience graph back in and opens the next round. `prepare_new_shots` and `put_new_shots_in` repair only the seconds where people left.

## How it thinks

Rules stop bad work. They don't make good work. This part is about judgement.

**1. Experience** ([`experience/`](experience/))

| File | What is in it |
|---|---|
| [`decisions/`](experience/decisions/) | 66 decisions across the six crafts. For each one: what a veteran looks at, the options, what each option costs, and how to tell that you chose badly |
| [`evidence.json`](experience/evidence.json) | 15 findings from large studies and from the studio's own measurements, each with its size and its limits |
| [`patterns.json`](experience/patterns.json) | What moved clicks in 13,670 headline experiments, how 942 real ads are built, and how long people watched 10,322 talks |
| [`cases.json`](experience/cases.json) | 36 pieces of work, most of them famous: what they chose, and the obvious thing they turned down |
| [`blender_map.json`](experience/blender_map.json) | 51 problems and the Blender feature that solves each one. The code was run in Blender 5.3 |

The AI gets the parts that fit your request at gate 2, and can ask for more with `look_up_experience`.

**2. The hook judge** ([`hook_judge.py`](experience/hook_judge.py))

It ranks opening lines, titles and subject lines by what real people clicked. It learned from 9,608 experiments and was tested on 4,062 others that it had never seen. When a pair had a clear winner, it named that winner 72% of the time. A coin gets 50%. The data is English news headlines from 2013 to 2015, so it breaks ties and doesn't decide.

```bash
python experience/hook_judge.py "Is your rent too high?" "My landlord texted me a photo of my own bed"
```

**3. The direction room** ([`direction_room/`](direction_room/))

Before any plan, the AI brings three different ideas. For every beat it has to say what is seen, what is heard, what the viewer is thinking and why they stay, and it has to name the seconds where people would leave. Code refuses one idea in three colours, ideas that aren't pictured, and beats where the viewer's mind doesn't move.

Then a separate AI compares them two at a time, in random order. It doesn't know which one the maker prefers. It can refuse all of them, up to twice. The plan has to follow the winner. Set `STUDIO_DIRECTIONS=off` in `critic.env` to skip this step.

**4. Your taste**

When you prefer one version over another, tell the AI why. `record_taste` saves it, and the director reads it before choosing. The critic at gate 5 still sees none of it.

## The retention loop

Send the retention graph of a published video back, as a YouTube Studio export, a list of points, a screenshot, or a screen recording of the statistics page. [`retention_doctor.py`](feedback_loop/retention_doctor.py) then:

1. finds the seconds where people left faster than that video's own normal rate, and ranks them by how much watching each fix could win back
2. looks at up to ten frames a second around each one, with the sound underneath, the cuts and the words
3. has a separate AI name the cause and the fix. If no cut can fix it, it describes a new shot that you can paste into an AI video tool. What it couldn't see is left out and not guessed
4. opens a re-do of only those steps. The other steps may slide in time, but not change
5. compares the next version's graph at the same seconds, and remembers which fixes worked and which didn't

If the line leaks everywhere, or three versions didn't move it, it sends you back to the direction room, because then the idea is the problem.

```bash
python feedback_loop/retention_doctor.py video.mp4 --curve retention.csv --transcript words.srt --views 5200 --out check/
```

Every curve falls, so nothing can hold it flat at the top. The aim is no cliffs, and a line above your own usual one. From your fourth video of similar length on, it compares you with yourself.

**With 13 or 100 views it works too, but as a guess.** One person is then a large part of the line. The answer is marked `EARLY`, it shows at most the two weakest moments, and nothing is saved as a lesson until both versions have 100 views.

### Repair only the seconds where people leave

[`shot_surgery.py`](feedback_loop/shot_surgery.py) keeps the rest of the video as it is.

1. `prepare_new_shots` gives you, for each weak moment, the picture it starts on, the picture it ends on, and a prompt for the new shot. It also writes one prompt for the whole video, with the weak parts replaced. That one needs a vision model
2. You make the new shot in any AI video tool, in Blender or with a camera. This repo doesn't generate video itself
3. `put_new_shots_in` puts it into the original. The voice and music run on untouched, and the length and frame rate stay the same

A weak stretch can also simply be cut out, which needs no new shot. The result is always a new file. You're told when a clip had to run too fast, or when a joint visibly jumps, and you get a picture of every joint.

```bash
python feedback_loop/shot_surgery.py prepare video.mp4 --moment 5.5-8 --out kit/
python feedback_loop/shot_surgery.py join video.mp4 --replace 5.5-8=new_shot.mp4 --cut 14-16.5 --out fixed.mp4
```

## Teach it with your own work

[`learn.py`](experience/learn.py) studies thousands of files on your own computer and saves only numbers and file names.

| It reads | It measures |
|---|---|
| Transcripts: `.srt`, `.vtt`, `.txt`, `.csv`, `.jsonl`, `.parquet` | Opening, speaking speed, sentence rhythm, questions, numbers, turns |
| Videos: `.mp4`, `.mov`, `.mkv`, `.webm` | Changes of picture, first change, longest wait, cuts, silence, loudness |
| Blender scenes: `.blend` | Lens, lamps and their balance, materials, easing. Scripts inside the file are never run |
| Web pages: `.html` | Headline, buttons, sections, words, form fields |

Give it results as well, such as views or average percentage viewed. It then shows your best and weakest pieces side by side. From 60 pieces on, it finds which habits go together with doing well, and checks each one on material it had set aside. Gate 2 uses what it finds.

```bash
python experience/learn.py my_videos/ --results results.csv --metric avg_viewed --name "my channel"
```

`results.csv` has a column `file` and one with your number. Subtitles and statistics of your own channel can be downloaded in YouTube Studio. `learn.py` never downloads anything itself.

### Thousands of YouTube transcripts in one command

```bash
npx github:fearlessgrowth300-coder/anti-slop-studio-os learn-youtube             # one file, about 385 MB
npx github:fearlessgrowth300-coder/anti-slop-studio-os learn-youtube --files 3   # more, from other parts
```

This downloads part of [YouTube-Commons](https://huggingface.co/datasets/PleIAs/YouTube-Commons), a collection of transcripts from videos that their creators published under CC BY. It leaves out machine translations, takes at most 20 videos from one channel, measures the rest and deletes the download. Only numbers are kept.

The collection has no view counts. So it teaches what is usual, and not what performs. To learn what performs, use your own videos with your own results.

Other YouTube videos are not touched. YouTube's terms don't allow bulk downloading without permission, and other people's scripts and ads belong to them.

## The Veteran Vaults

| Vault | Built on |
|---|---|
| [`video_editing_pro.json`](veteran_vaults/video_editing_pro.json) | Walter Murch's Rule of Six, continuity grammar, broadcast sound and motion |
| [`motion_graphics_pro.json`](veteran_vaults/motion_graphics_pro.json) | The 12 principles of animation, easing curves, broadcast sound |
| [`viral_script_pro.json`](veteran_vaults/viral_script_pro.json) | Click confirmation, open loops, pattern interrupts, writing for the ear |
| [`blender_3d_game.json`](veteran_vaults/blender_3d_game.json) | Topology, PBR values, texel budgets, baking, silhouette lighting, game feel |
| [`full_stack_product_pro.json`](veteran_vaults/full_stack_product_pro.json) | WCAG contrast, type scales, visual hierarchy, defensive engineering |
| [`marketing_persuasion_pro.json`](veteran_vaults/marketing_persuasion_pro.json) | Hopkins, Ogilvy, Schwartz and Sugarman |

Each vault holds master laws, detailed rules, limits and a ban list. Every law and rule has an id, and the blueprint has to cite them. Every video cut also names the Murch priority it serves, from `VE-M1` (emotion, 51%) to `VE-M6` (3D continuity, 4%).

The ban lists are checked by code where code can: phrases in scripts, clichés in plans, unapplied scale, n-gons on rigged meshes, pure black or white materials, objects sinking through the floor, low contrast, purple SaaS gradients, swallowed errors, buzzwords and competing calls to action. The vision model and the critic judge the rest.

## Creator memory

One file, `~/.anti-slop-studio/creator_profile.json`, is read at the start of every job:

- **Your brand:** voice, colours, fonts, loudness target and banned words. A banned word in a script, email or page is a hard rejection. Tell the AI your brand once and it saves it with `save_creator_brand`, or edit the file.
- **Mistakes the critic found.** A flaw that keeps coming back is counted and moves to the top.
- **What worked with real people.** After publishing, give the AI your numbers and it saves them with `log_post_publish_feedback`. A video wins with at least 72% still watching at 3 seconds and 55% viewed on average. These marks are studio defaults, so change them in [`retention_ingestor.py`](feedback_loop/retention_ingestor.py). For emails, ads, pages and games, give any numbers you have and say whether it worked.

The critic never sees this file, so it stays cold. To see what is saved, run `python layer0_creator_memory/memory_store.py`.

## The surgical patch

When the critic or the vision check rejects a draft, each flaw is matched to the step it belongs to. Only those steps may change, in the blueprint and in the work:

| Work | What is locked |
|---|---|
| Scripts and marketing copy | Every other paragraph, word for word |
| Blender | Every other object: mesh, movement and materials |
| Web pages | Every other section's HTML. Shared CSS is not compared |
| Video and motion graphics | Only the blueprint, because every export changes every frame |

A flaw about the whole piece opens every step. So does a new request from you. After three refusals in a row the lock opens by itself, because some fixes really do need a neighbour. The whole piece is judged again either way.

## The three laws

These are enforced by code in Port 1 and Port 2, not by asking the AI nicely.

**1. The Why-Gate** ([`why_gate.py`](layer3_blueprint_gate/why_gate.py))

- Every video cut, main graphic, 3D object, paragraph and page section needs its own `human_reason`: what a person feels or understands there that they would miss without it.
- A missing, vague or copied reason raises `WhyGateError`. Nothing can be made until it is fixed.
- The finished work is compared with the plan. A cut, object or paragraph that has no reason is rejected, even if it looks fine.

**2. Eyes and ears** ([`loopback.py`](layer4_sandboxes/loopback.py))

- **Video:** one frame for every second, the first frame after each cut, and a drawing of the sound wave. Videos over two minutes use wider steps, and the report says so.
- **Video ads:** three extra questions. Is the product seen working within 2 seconds? Does a prop steal the screen? Is there a real button at the end? These are defaults. A plan may break one on purpose with `specs.departures`, if it says what the viewer wins and what holds them in the meantime.
- **Blender file:** the shot, a turnaround with a ground-level view, and silhouettes. Objects that sink through the floor are measured and rejected.
- **Web page:** a real browser opens it at phone and desktop size, measures contrast, type, layout and errors, then cuts the data requests to see whether the page survives.
- **Live Blender:** after every change, the lock takes a viewport picture and sends it back to the AI with the questions.
- A vision model must answer each question with evidence: *Is anything clipping through the floor? Is the screen cluttered? Does any pause feel awkward?* Any "yes" sends the work back.

**3. A critic with zero memory** ([`rejection_loop.py`](layer5_ruthless_critic/rejection_loop.py))

- Every verdict is a new, separate call. The critic gets the request, who is watching, the measurements and the draft.
- It never gets the `human_reason`s, the plan, your creator memory, the maker's notes, the number of re-dos or earlier verdicts.
- The maker can't bring its own score. If no separate critic is set up, nothing can be approved.
- Changing the draft between gate 4 and gate 5 sends it back to gate 4.

## Three ways to connect it

| How you use AI | Port | Start with |
|---|---|---|
| Claude, OpenAI Codex, Cursor, Windsurf (Devin Desktop), VS Code | [1. One-command MCP install](#port-1-desktop-and-coding-ais) | `npx github:fearlessgrowth300-coder/anti-slop-studio-os install` |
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
... install --web                 # also install the web page check (uses your Chrome or Edge)
... install --rules               # also add the standing rule to AGENTS.md in this folder
... status
... uninstall                     # put everything back
```

Your old settings are saved beside each file as `*.before-anti-slop`. A settings file with comments in it is never rewritten. You get the lines to paste instead.

**What happens on each message**

| App | Your message is read before the AI sees it | The AI gets the job details automatically | Tools are blocked until the blueprint passes |
|---|---|---|---|
| Claude Code | Yes | Yes | Yes |
| OpenAI Codex | Yes, after you trust the hooks once with `/hooks` | Yes, the same way | Yes |
| Windsurf (Devin Desktop) | Yes | Yes in the Devin agent. The older Cascade agent relies on the standing rule | Yes |
| Cursor | Yes | No. A session note tells it to call `start_studio_pipeline` first | Yes |
| VS Code (Copilot) | Yes | No. The server tells it to call `start_studio_pipeline` first | Yes. Copilot hooks are a preview feature |
| Claude Desktop | No. It has no message hooks | No. The server tells it to call `start_studio_pipeline` first | Only servers behind the lock, such as Blender |

"Blocked" covers Blender and video tools, `blender` and `ffmpeg` commands, Blender Python files, and, while a job about them is open, script files, page files, and tools that send mail or publish sites. It is a guardrail against lazy work, not a security boundary. An AI with a full shell could get around it, for example by starting ffmpeg from inside another program.

To lock another server yourself, put this in front of its command:

```bash
python ~/.anti-slop-studio/app/mcp_server/tool_locks.py --wrap video_editing -- your-video-server
```

**OpenAI Agents SDK, or manual setup:** clone the repo, run `pip install -r mcp_server/requirements.txt`, then `python mcp_server/interceptor.py --print-config openai-agents`. It also prints setup for `claude-code`, `claude-desktop` and `cursor`. The smallest setup is this block, with your own path:

```json
{
  "mcpServers": {
    "anti-slop-studio-os": {
      "command": "python",
      "args": ["/ABSOLUTE/PATH/TO/anti-slop-studio-os/mcp_server/server.py"]
    }
  }
}
```

That block alone gives the AI the gates, but it doesn't lock your other tools. The installer and `--print-config` add the lock.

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

First three ideas are pictured and the critic model picks one. Then Agent A plans, Agent B builds, the eyes look at the result, and Agent C judges it cold. Each is a separate call. A creative message goes through the full loop. Anything else gets a normal answer.

```python
result = studio.run("...")
result.passed       # False if it still has problems after every re-do
result.problems     # what is still wrong
result.score        # the critic's overall score. 9.0 is needed, or set pass_score=
result.redos, result.scores, result.assumptions, result.blueprint
result.direction    # the idea that won, why, and the ones that lost
```

After publishing, `studio.retention("My video", "retention.csv", video="v1.mp4", views=5200)` returns the drops, their causes and the fixes. Send the next version under the same name. `studio.new_shots("v1.mp4", piece="My video")` makes the repair kit, and `studio.put_in("v1.mp4", [{"from_s": 5.5, "to_s": 8, "clip": "new.mp4"}])` puts the new shot in. `rank_opening_lines([...])` is the hook judge.

Any model works, because a model is only a function:

```python
studio = Studio(my_model, critic=another_model, eyes=a_vision_model)   # each is f(system, prompt, image_paths) -> text
```

Your function must start a new conversation on every call. If it keeps a chat history, the critic isn't cold.

**Web pages and marketing** need nothing extra, apart from `pip install playwright` for web.

**Memory** is off in the SDK, so users on a server never get mixed up. Turn it on with `Studio.claude(memory=CreatorMemoryStore("path/to/user.json"))`, or `memory: true` in Node.

**3D, motion and video** need a real file to look at, so pass a `render` function that turns the draft into a `.blend` or a video. One for Blender is included. It runs code written by the AI on your computer, so use a container if you don't trust that.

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

**Cost:** one creative message uses at least five model calls, and up to about 25 for a script if every idea, plan and draft is rejected. 3D and video can use about 31, because each draft is also looked at. Lower it with `max_redos` and `pass_score` in Python, or `maxRedos` and `passScore` in Node. `claude` and `openai` use your own API key.

## Port 3: web chatbots and skills

| Where | What to do |
|---|---|
| **Claude skills** | Upload [`anti-slop-studio-skill.zip`](connection_ports/web_skill/anti-slop-studio-skill.zip) |
| **Claude Projects, Custom GPTs** | Paste [`PROJECT_INSTRUCTIONS.md`](PROJECT_INSTRUCTIONS.md) into the instructions. Unzip the skill and upload its files as knowledge |
| **Open-source agents that read SKILL.md** | Clone this repo into the agent's skills folder. `SKILL.md` is at the top level |

The AI then shows a `<Blueprint>` and a `<Critic_Score>` before the final work. Plain questions get a plain answer.

This port is instructions only. Nothing outside the chat can stop the AI from skipping a step. Unless it can start a sub-agent, the same AI also plays the critic, and it has to label that a self-review. Use Port 1 or 2 when the three laws have to be enforced.

After you change a rulebook, rebuild the zip with `python connection_ports/web_skill/build_skill.py`.

## Extra tools

- **ffmpeg**, for checking videos and motion graphics
- **Playwright**, for checking web pages. The installer adds it with `--web`
- **Blender 4.2 or newer**, for checking 3D. If it isn't found, set `STUDIO_BLENDER` to its full path

## Set up the critic

This is for Port 1. The same choice is used for the vision check. The first one that is available is used:

| Critic | What it needs |
|---|---|
| `anthropic` | `ANTHROPIC_API_KEY`. `STUDIO_CRITIC_MODEL` is optional |
| `openai` | `OPENAI_API_KEY` and `STUDIO_CRITIC_MODEL`, a model that can see images. `OPENAI_BASE_URL` works for compatible services |
| `claude` | Claude Code, installed and signed in. Each review is a new process with no tools, settings, history or memory |
| `codex` | OpenAI Codex, installed and signed in with your ChatGPT plan. Each review is a new process in an empty folder, with no saved session, settings or MCP servers. Codex still reads a personal `~/.codex/AGENTS.md`, so the review is told to leave that aside |

Put the settings in `~/.anti-slop-studio/critic.env`, which the installer creates. That file is read by every app. To see which critic will be used, run `... status`.

Set `STUDIO_CRITIC` to force one. Two more are possible: `command` runs your own program from `STUDIO_CRITIC_CMD`, and `host` lets the app review its own work. `host` breaks law 3, so it is never chosen for you, and the result is labelled as a self-review.

**The pass mark is 9.0**, which is strict on purpose. Many good drafts will need several re-dos, and some will be released with problems. Set `STUDIO_PASS_SCORE=8.5` in `critic.env` if it costs you too much time or credit.

Each review sends the draft to that provider and uses your credit or plan. 3D and video use two calls per draft: one to look, one to judge.

## Your controls

```bash
python ~/.anti-slop-studio/app/mcp_server/tool_locks.py --status    # what is open and what is locked
python ~/.anti-slop-studio/app/mcp_server/tool_locks.py --off       # switch the studio off
python ~/.anti-slop-studio/app/mcp_server/tool_locks.py --on
python ~/.anti-slop-studio/app/mcp_server/tool_locks.py --reset     # forget the current job
```

Claude Code keeps one job per project. For it, run these with `CLAUDE_PROJECT_DIR` set to your project folder. The other apps share one job between them, so finish or reset one before you start a different one in another app.

## Use the sandboxes on their own

```bash
python layer4_sandboxes/script_read_aloud.py script.txt --target-seconds 30
python layer4_sandboxes/video_playback_sim.py draft.mp4 --out check/ --aspect 9:16
python layer4_sandboxes/blender_render_check.py scene.blend --out check/ --subject Hero
python layer4_sandboxes/web_page_check.py http://localhost:3000 --out check/
python layer4_sandboxes/copy_read_check.py email.txt
```

They exit with 0 when clean, 1 when something failed, and 2 when nothing could be checked.

## Make it yours

The rulebooks are plain JSON in `veteran_vaults/`. Change a rule, a limit or a banned phrase and it applies to the next request. The numbers are starting defaults, not scientific laws.

## Limits

- The marketing check lists claims, quotes and deadlines. It can't know whether they are true, so you have to confirm them.
- The web check covers contrast and layout. It is not a full accessibility or security audit.
- The experience files are written knowledge and measured patterns. They sharpen the choices, but they can't promise that a piece performs or beats a good human.
- The hook judge, the ad patterns and the lecture data each come from one kind of source. Your own numbers are worth more, so feed them in.
- The case library explains why things worked in the studio's own view. Nobody can measure that afterwards.
- One published result is a clue, not proof. The memory keeps the numbers so you can judge.
- Script timing and drop-off points are estimates from the text, in English only. They are not audience data.
- The Why-Gate catches empty and copied reasons. A reason can still be specific and wrong, which is the critic's job to notice.
- The AI sees still frames and a picture of the sound. It doesn't hear anything or see motion. Silence, loudness and movement are measured.
- Cuts between two very similar shots can go undetected. A planned cut that wasn't found is reported as a warning.
- Floor clipping is measured against the largest flat, level surface. On uneven ground, only the vision model checks it.
- Tone signals are found by pattern matching. They are hints for the AI to check.

## Data and credits

- Hook judge and headline patterns: [Upworthy Research Archive](https://doi.org/10.1038/s41597-021-00934-7) by Matias, Munger, Le Quere and Ebersole, CC BY 4.0. Only word weights and averages are included. Tests from June 2013 to January 2014 were left out because of a known fault in how visitors were split.
- Ad patterns: [Ads-1k](https://arxiv.org/abs/2209.12164) by Tang and others, BSD-2-Clause. Only counts are included.
- YouTube-Commons by PleIAs is downloaded only when you run `learn-youtube`. Nothing from it is in this repo.
- Talks: [VLE dataset](https://arxiv.org/abs/2011.02273) by Bulathwela and others. Only averages are included.
- The studies in `evidence.json` are named there, in the studio's own words.

## Files

```
anti-slop-studio-os/
├── PROJECT_INSTRUCTIONS.md      # Master prompt for Claude Projects and Custom GPTs
├── SKILL.md                     # Drop-in agent skill
├── state_machine.json           # Every state, gate and exit
├── mcp_server/
│   ├── server.py                # The gates as MCP tools
│   ├── interceptor.py           # The 5-gate state machine and the message hook
│   ├── tool_locks.py            # Locks Blender, video and script tools until gate 3
│   └── requirements.txt
├── layer0_creator_memory/       # Gate 0
│   └── memory_store.py
├── experience/                  # Gate 2: how to decide
│   ├── decisions/               # One playbook per craft
│   ├── evidence.json, patterns.json, cases.json, blender_map.json
│   ├── library.py               # Finds the parts that fit a question
│   ├── hook_judge.py, hook_judge.json
│   ├── learn.py, study.py       # Learn from your own transcripts, videos, scenes and pages
│   ├── commons.py               # Learns from YouTube-Commons
│   └── build_from_data.py       # Rebuilds the numbers from the open data
├── direction_room/              # Between gates 2 and 3
│   ├── direction_form.json
│   ├── creative_director.md
│   └── direction_gate.py
├── feedback_loop/
│   ├── retention_doctor.py      # The graph goes in, the re-do comes out
│   ├── shot_surgery.py          # New shots for the weak seconds, the rest stays
│   └── retention_ingestor.py    # Real results become memory
├── veteran_vaults/              # Gate 2
│   ├── video_editing_pro.json
│   ├── motion_graphics_pro.json
│   ├── viral_script_pro.json
│   ├── blender_3d_game.json
│   ├── full_stack_product_pro.json
│   └── marketing_persuasion_pro.json
├── layer1_psychology/           # Gate 1
│   ├── attention_model.md
│   └── subtext_scanner.py
├── layer3_blueprint_gate/       # Gate 3
│   ├── blueprint_schema.json
│   ├── why_gate.py
│   └── surgical_patch.py
├── layer4_sandboxes/            # Gate 4
│   ├── loopback.py
│   ├── blender_render_check.py
│   ├── video_playback_sim.py
│   ├── script_read_aloud.py
│   ├── web_page_check.py
│   └── copy_read_check.py
├── layer5_ruthless_critic/      # Gate 5
│   ├── director_persona.md
│   └── rejection_loop.py
└── connection_ports/
    ├── mcp_installer/           # Port 1
    ├── sdk/python/, sdk/node/   # Port 2
    └── web_skill/               # Port 3: the zip to upload
```
