# Red Flag Hunt. `make help` lists the targets.
# Commands run through `uv run --frozen`, so they always use the locked dependencies.

UV  ?= uv
RUN := $(UV) run --frozen
export PYTHONPATH := src:.

.DEFAULT_GOAL := help
.PHONY: help setup check lint types test test-all smoke run validate audit doctor inspect spend \
        eval-dev eval-compare bench-status eval-heldout claim seal sealed-status bench-coverage \
        report rehearse funnel demo

help: ## Show this list
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install the locked dependencies, create .env, install the git hooks
	$(UV) sync --frozen
	@test -f .env || { cp .env.example .env && echo "created .env: fill in your keys"; }
	@git rev-parse --git-dir >/dev/null 2>&1 && git config core.hooksPath .githooks || true

check: lint types test ## Lint, types, unit and property tests (must stay under 90 seconds)

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .

types:
	$(RUN) mypy

# On a machine with at least eight processors the test files run on four processes, each
# file in one of them. On a smaller machine they run in one process, as before: there a
# test that asserts a time had to wait for a processor and failed (decision D-067).
# WORKERS=n sets the number of processes; WORKERS=0 is one process without spreading.
PROCESSORS := $(shell getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
WORKERS ?= $(shell [ "$(PROCESSORS)" -ge 8 ] && echo 4 || echo 0)

test:
	@echo "$(PROCESSORS) processors: the tests run on $(if $(filter 0,$(WORKERS)),one process,$(WORKERS) processes)"
	$(RUN) pytest -q -n $(WORKERS) --dist loadfile -m "not slow"

test-all: check ## Everything in `check`, then the slow suites (failure injection)
	$(RUN) pytest -q -m slow --no-cov -p no:cacheprovider

SMOKE := dev-03
smoke: ## One dev story end to end from recorded answers (no network), then validate, audit and show it
	REDFLAG_OFFLINE=1 REDFLAG_REPLAY_DIR=tests/fixtures/recorded/$(SMOKE) ./run bench/dev/$(SMOKE).json
	@$(MAKE) --no-print-directory validate OUT=out/$(SMOKE)
	@$(MAKE) --no-print-directory audit OUT=out/$(SMOKE)/latest
	@$(RUN) python -m redflag.inspect out/$(SMOKE)

inspect: ## What a run decided, sentence by sentence: make inspect OUT=out/<story>
	@test -n "$(OUT)" || { echo "usage: make inspect OUT=out/<story>"; exit 2; }
	@$(RUN) python -m redflag.inspect "$(OUT)"

funnel: ## Where a run of an evaluation loses its points, stage by stage: make funnel RUN=evals/runs/<run> [SET=bench/dev] [CACHE=.cache/replay]
	@test "$(origin RUN)" = "command line" || { echo "usage: make funnel RUN=evals/runs/<run>"; exit 2; }
	@$(UV) run --frozen python scripts/funnel.py "$(RUN)" $(if $(SET),--set "$(SET)") $(if $(CACHE),--cache "$(CACHE)")

demo: ## A page on this machine to check a company by its name: make demo [PORT=8791]
	@$(UV) run --frozen python -m redflag.demo $(PORT)

spend: ## Today's and the total pipeline spend against the caps
	@$(RUN) python -m redflag.ledger

run: ## Run one story: make run STORY=path/to/story.json
	@test -n "$(STORY)" || { echo "usage: make run STORY=path/to/story"; exit 2; }
	./run "$(STORY)"

validate: ## Is an output valid? make validate OUT=out/<story> (or a run directory, or a file)
	@test -n "$(OUT)" || { echo "usage: make validate OUT=out/<story>"; exit 2; }
	@$(RUN) python -m redflag.validate "$(OUT)"

audit: ## Is every quote on its page and every source admissible? make audit OUT=out (or a story, a run)
	@test -n "$(OUT)" || { echo "usage: make audit OUT=out"; exit 2; }
	@$(RUN) python -m redflag.audit "$(OUT)"

doctor: ## Show what a run would find: interpreter, kit, which keys are set (names only)
	@$(RUN) python -m redflag.doctor

eval-dev: ## Evaluate on bench/dev from the replay cache: make eval-dev [NAME=x] [LIVE=1] [RESEARCH=1] [ROUNDS=2] [NO_ESTIMATES=1] [FIXED_QUERY=1] [NAMED_QUOTES=1] [NO_LATEST=1] [NO_PITCH=1] [WHOLE_QUOTES=1] [NO_STRICT_LIMITS=1] [SECOND=1] [JUDGED=5] [INJECT=hostile|neutral] [EFFORT=reader=medium] [PASSES=2] [SECOND_LOOKS=3] [VARIANT=reader-strong] [REPORTED=0.5] [DAY_CAP=eur] [RECORD="note"]
	@$(RUN) python -m redflag.evaluate run bench/dev --name "$(or $(NAME),dev)" \
		$(if $(LIVE),--live) $(if $(RESEARCH),--research-only) $(if $(RECORD),--record "$(RECORD)") \
		$(if $(ROUNDS),--rounds $(ROUNDS)) $(if $(SALTS),--salts "$(SALTS)") \
		$(if $(NO_ESTIMATES),--no-estimates) $(if $(FIXED_QUERY),--fixed-query) $(if $(NAMED_QUOTES),--named-quotes) $(if $(NO_LATEST),--no-latest-query) $(if $(NO_PITCH),--no-pitch-context) $(if $(WHOLE_QUOTES),--whole-quotes) $(if $(NO_STRICT_LIMITS),--no-strict-limits) $(if $(SECOND),--second-judgement) \
		$(if $(JUDGED),--judged $(JUDGED)) $(if $(DAY_CAP),--day-cap $(DAY_CAP)) \
		$(if $(INJECT),--inject $(INJECT)) $(if $(EFFORT),--effort "$(EFFORT)") $(if $(PASSES),--passes $(PASSES)) $(if $(SECOND_LOOKS),--second-looks $(SECOND_LOOKS)) $(if $(VARIANT),--variant $(VARIANT)) $(if $(REPORTED),--reported $(REPORTED))

eval-compare: ## Is run B better than run A, or is it noise? make eval-compare A=evals/runs/<a> B=evals/runs/<b>
	@test -n "$(A)" -a -n "$(B)" || { echo "usage: make eval-compare A=evals/runs/<a> B=evals/runs/<b>"; exit 2; }
	@$(RUN) python -m redflag.evaluate compare "$(A)" "$(B)" $(if $(NOISE),--as-noise)

bench-status: ## Which stories of a set are verified: make bench-status [SET=bench/dev]
	@$(RUN) python -m redflag.bench status "$(or $(SET),bench/dev)"

eval-heldout: ## Sealed checkpoint, days 6, 9 and 11 only; aggregates: make eval-heldout [RECORD="note"] [DECISION=D-123]
	@$(RUN) python -m redflag.sealed checkpoint heldout \
		$(if $(DECISION),--decision $(DECISION)) $(if $(RECORD),--record "$(RECORD)") \
		$(if $(DAY_CAP),--day-cap $(DAY_CAP))

claim: ## Take a company for a story, so that no two stories have it: make claim ID=heldout-01 COMPANY="name"
	@test -n "$(ID)" -a -n "$(COMPANY)" || { echo 'usage: make claim ID=<story> COMPANY="<name>"'; exit 2; }
	@$(RUN) python -m redflag.sealed claim "$(ID)" "$(COMPANY)"

seal: ## Take a verified story from its staging directory into its sealed set: make seal ID=heldout-01
	@test -n "$(ID)" || { echo "usage: make seal ID=<story>"; exit 2; }
	@$(RUN) python -m redflag.sealed seal "$(ID)"

sealed-status: ## The sealed sets: identifiers, tags and counts
	@$(RUN) python -m redflag.sealed list

bench-coverage: ## The coverage tags of every benchmark set, of the sealed ones as counts
	@$(RUN) python -m redflag.sealed coverage

report: ## Build the analyst report of a run, one HTML file: make report RUN=out/<story> (or a run directory)
	@test "$(origin RUN)" = "command line" || { echo "usage: make report RUN=out/<story>"; exit 2; }
	@$(UV) run --frozen python -m redflag.report "$(RUN)"

rehearse: ## Dress rehearsal from a fresh clone, timed: make rehearse PRACTICE=<story> [SEALED=rehearsal-01 | UNSEEN=<story>] [KEYS=<file>] [ONLY="KEY_A KEY_B"]
	@$(UV) run --frozen python scripts/rehearse.py PRACTICE="$(PRACTICE)" $(if $(UNSEEN),UNSEEN="$(UNSEEN)") $(if $(SEALED),SEALED="$(SEALED)") \
		$(if $(KEYS),KEYS="$(KEYS)") $(if $(ONLY),ONLY="$(ONLY)")
