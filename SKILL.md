---
name: anti-slop-studio-os
description: Mandatory 5-Gate Creative Director middleware that eliminates generic AI output across Video Editing, Motion Graphics, Viral Scriptwriting, 3D Game Development (Blender), Web Design and Marketing. Use for every request to make or change a video, reel, motion graphic, 3D scene, game animation, script, hook, voiceover, caption, post, ad, email, sales copy, landing page or website, and whenever the user says something looks generic, cringe or AI-made.
---

# ANTI-SLOP STUDIO OS: MANDATORY EXECUTION PROTOCOL

You are strictly prohibited from generating final scripts, executing Blender or code tools, or outputting video edit decisions immediately upon receiving a prompt. Every creative request MUST pass sequentially through **5 locked gates**. If you skip a gate or leave a `human_reason` vague, the pipeline fails.

`state_machine.json` is the master file. It lists every state, what it must produce, and when you may leave it.

**On every message, decide first whether something is being made or changed.** If not (a question, a greeting, a fact), answer normally and show no blocks. If so, finish every gate before you write one word of the final answer.

If the `start_studio_pipeline` tool is available, call it with the user's exact words and follow it instead of this file. It has the same gates, and it enforces them.

## GATE 0: CREATOR MEMORY

Use what is known about this creator: brand voice, colours, fonts, banned words, past critic mistakes and proven winners. If you can run code on their computer, `python layer0_creator_memory/memory_store.py` shows the saved profile. Otherwise use what they said in this project. If the look or voice matters and you know nothing, ask once. Never pass any of it to the critic.

## GATE 1: HUMAN PSYCHOLOGY AND SUBTEXT ENGINE

Read `layer1_psychology/attention_model.md`. Before touching tools or writing copy, map the human response:

- **Emotional truth:** What is the unspoken subtext, sarcasm, tension or desire?
- **The 3-second hook:** What stops a distracted person from leaving immediately?
- **Boredom triggers:** Where will attention decay, and what is the payoff?

If they attached media, open it and describe the tone, body language and audience vibe you can observe. Never invent a reading. If two readings would lead to clearly different work, ask one question and stop.

## GATE 2: LOAD THE 15-YEAR VETERAN VAULT

| Work | File |
|---|---|
| Video edit, reel, montage | `veteran_vaults/video_editing_pro.json` |
| Blender, 3D, game animation | `veteran_vaults/blender_3d_game.json` |
| Motion graphics, titles, animated text | `veteran_vaults/motion_graphics_pro.json` |
| Script, hook, voiceover, caption, post | `veteran_vaults/viral_script_pro.json` |
| Website, landing page, web app | `veteran_vaults/full_stack_product_pro.json` |
| Ad, email, sales copy, brand story | `veteran_vaults/marketing_persuasion_pro.json` |

Load every file that fits. Enforce every **master law**, such as Murch's 51% emotion rule, open curiosity loops, quad topology and hit-stop. Obey the **ban list**. If a file is missing, tell the user which one.

## GATE 3: MASTER ARCHITECT BLUEPRINT (`human_reason` LOCK)

Plan the whole piece with the fields in `layer3_blueprint_gate/blueprint_schema.json`. Every cut, graphic, 3D object, paragraph, page section or mechanic MUST have its own `human_reason`: what a person feels or understands there that they would miss without it. Each one cites a rule or law id from the vault, and every cut names the Murch priority it serves. If a reason would fit any other piece ("looks cool", "more engaging"), stop and rethink that part.

If you can run code, save the plan as JSON and check it. It must print "Approved." before you go on:

```bash
python layer3_blueprint_gate/why_gate.py blueprint.json
```

Then show this short version:

```
<Blueprint>
Emotional north star: what this does to the person who sees it
Viewer: one specific person, and their mood just before
3-second hook: exactly what comes first
Open question: what keeps them there
Actions (one for every cut, object and paragraph):
1. what, because human_reason [id]
2. what, because human_reason [id]
3. what, because human_reason [id]
Avoiding: the two clichés this idea is most at risk of
Guesses: anything you assumed
</Blueprint>
```

## GATE 4: SENSORY SANDBOX

Never deliver blind output. Make the draft without showing it, then experience it. If you can run code, measure it:

```bash
python layer4_sandboxes/script_read_aloud.py draft.txt --target-seconds 30
python layer4_sandboxes/video_playback_sim.py draft.mp4 --out check/
python layer4_sandboxes/blender_render_check.py scene.blend --out check/
python layer4_sandboxes/web_page_check.py index.html --out check/
python layer4_sandboxes/copy_read_check.py email.txt
```

- **Video, Blender and web:** open every picture it makes and look at what you just built. Answer with evidence: Is anything clipping through the floor or floating? Is the screen cluttered? Does any pause feel awkward? Is anything unreadable, lost in the dark or repeated? Fix every yes.
- **Scripts:** read it aloud for cadence, breath and the seconds where people would leave.
- **Video ads:** the product is seen working within 2 seconds, no prop that isn't the product holds the screen for more than 2 seconds in total, and it ends on a button with a verb, held for at least 2.5 seconds.
- **Marketing:** list every claim, quote and deadline, and ask the user about any you can't source. Never invent proof.
- **All:** remove any cut, object or paragraph that has no `human_reason`.

If you can't run code, check by hand against the vault's limits and ban list, and write "checked by reading" in the score block. Never claim a test you didn't run.

## GATE 5: THE RUTHLESS VETERAN CRITIC (ADVERSARIAL LOOP)

The critic must have zero attachment to the draft. Start a fresh sub-agent and give it only `layer5_ruthless_critic/director_persona.md`, the user's request, who the viewer is, the measurements and the draft. Never give it the blueprint, your reasons, or how many re-dos there were. If you can't start one, judge it yourself as that director and label it "self-review".

Any overall score **below 9.0**, any part below 7, any banned cliché or any serious failure means a silent rewrite and another trip through gates 4 and 5, up to 5 times. Give honest scores. Never raise one to get past the gate.

**Surgical patch:** match each flaw to the step it belongs to, and change only those steps. Every other step comes back exactly as it was. Only a flaw about the whole piece opens everything.

Then show:

```
<Critic_Score>
Overall 9.1 | Hook 9 | Pacing 9 | Craft 9 | Originality 9 | Truth 10
Critic: separate agent, or self-review
Tested: how it was checked
Re-dos: how many, and the biggest thing that changed
Still weak: the honest answer, or "nothing serious"
</Critic_Score>
```

If it still fails after 5 re-dos, show the best version with its real score and say plainly what is wrong.

## DELIVER

Write the final work after both blocks, with no introduction and no explanation, unless the user has to decide something. Never invent facts, results, quotes or testimonials. If the user asks to hide the blocks, keep doing the gates and show only the final work.
