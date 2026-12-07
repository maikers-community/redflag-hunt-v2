---
name: kit-intake
description: Use when the organiser's starter kit has appeared or changed under vendor/kit/, when Johannes says the kit has arrived, or on the event day when the kit differs from the version in the repository.
---

# Kit intake

Brief, section 3. The first session after the kit appears does this and nothing else.
From then on the kit is the highest authority: where it contradicts the brief, follow
the kit and record the change in `docs/DECISIONS.md`.

1. **Freeze the kit as received.** Johannes places it unmodified in `vendor/kit/`. Before
   running anything from it: `uv run --frozen python scripts/kit_manifest.py --write`.
   If reading the kit shows that it writes into its own directory while running (a
   cache, for example), name that directory with `--runtime-dir <dir>`. Commit the kit and
   `vendor/kit.manifest.json`. Never edit a kit file (invariant I4); a guard and a test
   enforce it.

2. **Read** the README and the source of the scorer, the matcher, the fetch helper and
   the search wrapper line by line. Write `docs/KIT_NOTES.md`: exact story format, output
   schema, run command and output location, matching semantics, word counting,
   normalisation, the blocklist, what the baseline does, and everything that contradicts
   the brief. Quote the kit's file and line for each point.

3. **Update every row of `docs/ASSUMPTIONS.md`** to confirmed or refuted, with the kit
   file that settles it. U1 first: how the matcher decides that a quote contains the
   deciding fact, and whether the URL is constrained.

4. **Write adapters** in `src/redflag/` that delegate search, fetch, matcher, schema and
   scorer to the kit, and return them from `load_kit`, with the kit's blocklist in
   `Kit.blocklist`. The stand-ins in `kit_shim/` remain as test doubles. Make `./run` follow the kit's command, story format and
   output location. Keep invariant I2: run its tests against the kit's schema.

5. **Conformance test.** The quote validator and the kit's matcher must agree on at
   least 1,000 generated cases, including the boundary cases (5, 6, 60 and 61 words;
   case, accents, spacing, number formats; a quote from the wrong page; a quote that
   runs over a line break, assumption U22).

6. **Measure.** Run the kit baseline and this system on the practice story, score both
   with the kit scorer, and record both in `evals/LEADERBOARD.md`. Check the derivation
   of brief 2.2 against the scorer. If a wrong contradiction costs more than that
   derivation assumes, read decision D-090 and put the second judgement of borderline
   cases (`REDFLAG_SECOND_JUDGEMENT=1`) to Johannes: a setting, not a change of code.

7. **Convert** existing benchmark keys to the kit's key format, so that one scorer scores
   everything.

The practice story and its key are story material: nothing from them may appear in
code, prompts or configuration (invariant I3). Benchmark companies must not be the
companies of the kit's stories.

On the event day, when only the kit changed: adapters only, then the conformance and
failure-injection suites, then the practice run.
