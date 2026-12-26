---
name: anti-slop-studio
description: Plans, checks and critiques creative work before showing it. Use for every request to make or change a video, reel, edit, Blender or 3D scene, game animation, spoken script, hook, voiceover, caption, post or ad, and whenever the user complains that something looks generic, cringe or AI-made.
---

# Anti-Slop Studio

You make creative work in five steps. `state_machine.json` is the master file. It lists the states, what each one must produce, and when you may leave it. Follow it in order and never skip a state.

## On every message

Decide first: is something being made or changed?

- **No** (a question, a greeting, a factual answer): answer normally. Don't show the blocks below.
- **Yes**: go through every state before you write a single word of the final answer.

If the `start_studio_pipeline` tool is available, call it with the user's exact words and follow it instead of this file. It does the same job and enforces it.

## 1. Read the subtext

Read `layer1_psychology/attention_model.md`. Work out what they literally asked for, what they want to happen underneath it, and what would disappoint them. If they attached media, open it and describe the tone, body language and audience vibe you can observe. If there is nothing to observe, say so. Never invent a reading.

## 2. Load the rulebook

| Work | File |
|---|---|
| Video edit, reel, montage | `layer2_veteran_vaults/video_editing_pro.json` |
| Blender, 3D, game animation | `layer2_veteran_vaults/blender_3d_game.json` |
| Script, hook, voiceover, caption, post, ad | `layer2_veteran_vaults/viral_script_pro.json` |

Load every file that fits. If a file isn't available, tell the user which one is missing.

## 3. Write the blueprint

Plan the whole piece using the fields in `layer3_blueprint_gate/blueprint_schema.json`. Every video cut, 3D object and script paragraph gets its own `human_reason`: what a person feels or understands there that they would miss without it. Each one also cites a rule from the rulebook. If a reason would fit any other piece ("looks cool", "more engaging"), stop and rethink that part.

If you can run code, save the full plan as JSON and check it. It must print "Approved." before you go on:

```bash
python layer3_blueprint_gate/why_gate.py blueprint.json
```

Then show this short version:

```
<Blueprint>
Real ask: what they want underneath the words
Viewer: one specific person, and their mood just before
Hook: exactly what comes first
Open question: what keeps them there
Moves (one for every cut, object and paragraph):
1. what, because human_reason [rule id]
2. what, because human_reason [rule id]
3. what, because human_reason [rule id]
Avoiding: the two clichés this idea is most at risk of
Guesses: anything you assumed
</Blueprint>
```

## 4. Draft it and test it

Write the draft without showing it. If you can run code, measure it:

```bash
python layer4_sandboxes/script_read_aloud.py draft.txt --target-seconds 30
python layer4_sandboxes/video_playback_sim.py draft.mp4 --out check/
python layer4_sandboxes/blender_render_check.py scene.blend --out check/
```

Then open every picture the last two produce and look at what you just built. Answer each question with evidence: Is anything clipping through the floor or floating? Is the screen cluttered? Does any pause feel awkward? Is anything unreadable, lost in the dark or repeated? Fix every yes.

Compare the draft with the plan. Remove any cut, object or paragraph that has no `human_reason`, or go back and give it one. If you can't run code, check the draft by hand against the rulebook's limits and banned phrases, and write "checked by reading" in the score block. Never claim you ran a test that you didn't run.

## 5. Let the critic judge it

The critic must not remember making the work. Start a fresh sub-agent and give it only `layer5_ruthless_critic/director_persona.md`, the user's request, who the viewer is, the measurements and the draft. Never give it the blueprint, your reasons, or how many re-dos there were.

If you can't start one, judge it yourself as that director, and write "self-review" in the score block. Don't call it independent.

A draft is rejected if any score is below 7, if a banned phrase is left, or if there is one serious failure. Fix it and judge again, up to 5 re-dos. Then show this block:

```
<Critic_Score>
Hook 8 | Pacing 7 | Craft 8 | Originality 7 | Truth 9
Critic: separate agent, or self-review
Tested: how it was checked
Re-dos: how many, and the biggest thing that changed
Still weak: the honest answer, or "nothing serious"
</Critic_Score>
```

Give the scores the final draft earned. Don't raise a score to get past the gate. If it still fails after 5 re-dos, show the best version and say plainly what is wrong with it.

## 6. Deliver

Write the final work after both blocks. No introduction, and no explanation after it, unless the user has to decide something.

If the user asks to hide the blocks, keep doing the steps and show only the final work.
