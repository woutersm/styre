# TODO

What is left, and what is deliberately not being done. The reasoning behind anything here
lives in `CLAUDE.md`; this file is the list, not the record.

## Open

- [ ] **An exit criterion that wraps loses its continuation lines.** `parse_phases` takes each
      `- ` line of `### Exit criteria` alone, so a criterion wrapped at 100 columns reaches the
      criteria list cut mid-sentence (the phase text itself is whole). Join indented lines.
- [ ] **A time limit per bash call** (~10 min), enforced by styre, not left to the agent.
      A hanging `uv run python` probe once cost 2 hours before the idle timeout fired.
- [ ] **`check`'s new-dependency warning misreads names as packages.** It has flagged a
      function, a file the phase creates and an attribute as libraries "this repo does not
      depend on yet". Match backticked names against the dependency manifest's own
      vocabulary, not any lowercase identifier.
      Scored over a real project's runs (`evals/results/advisories.md`), 31% of the phases it
      flagged went badly against a base rate of 49%: as it stands it is noise.
- [ ] **Harder interface scenarios.** Every scenario in `evals/results/interface.md` passes
      5/5, so they catch regressions in styre's interface but cannot tell two models apart.
      First gap: a relay, a phase continued from its progress file in a fresh process, the
      one mechanism no scenario exercises against a real model.

- [ ] **Benchmark M5.** `docs/v2.md` has results for M0, M2, M3 and M4 and none for M5. No
      number shows what the reviewer's fix phase or `docs/memory.md` adds to a run or
      costs it. Run the briefs on the reference host with the full v2 and report it against
      v1's baseline: the benchmark measures a milestone, it does not decide whether it
      stays, and there are no ablations (both decided 2026-10-25). The host's model changed
      on 2026-12-04, so the first run is also that model's baseline.
- [ ] **A review test that fails for the wrong reason still proves its finding.** `prove`
      refuses a command that timed out or could not run (return codes 124, 126, 127). A
      test file with an import error also exits non-zero, and becomes an acceptance test
      the fix phase cannot pass.
- [ ] **The frontier roles no longer read the target repository's `CLAUDE.md` on their
      own.** `--restricted` (since 0.26.0) leaves it unread with the rest of the
      interactive setup. Decide whether the planner's prompt should name it.
- [ ] **Check the Claude Code version on the run host.** `--restricted` was verified on
      2.1.337 only. An older `claude` that does not know the flag fails every role call.

## Known limitations

Understood, not scheduled. None is currently worth code.

- **A host that keeps talking but makes no progress is invisible to the idle watchdog.**
  `--timeout` measures silence. A model server in a memory-thrash loop prints throughout. A
  throughput detector would catch it and is not worth the complexity yet.
- **The live renderer garbles parallel tool calls.** pi emits two `toolcall_start` events
  before either executes; `render_event` assumes strict interleaving, so arguments and
  check-marks land on one line. Cosmetic: `events.jsonl` is correct.
- **No test uses a real, slow gate.** The fixture gate is `test -f done.txt`.

## Parked: ask before starting

- Spend and time budgets, a placeholder scan, parallel phases, run notifications, a queue
  of designs (the director chains runs, `skills/styre/DIRECTOR.md`).
- A preflight check of the model host (`/v1/models`): an unreachable host already stops the
  run at phase 1.
- **Not again without a new reason:** hidden held-out tests (built and removed as more
  complexity than they were worth); a model call outside a role runner, such as an ad-hoc
  escape hatch or a run narrative (`CLAUDE.md`, "Models only at fixed points"); a web viewer or live panel (`summarize` and the log are how a run
  is read).
