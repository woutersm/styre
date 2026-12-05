# TODO

What is left, and what is deliberately not being done. The reasoning behind anything here
lives in `CLAUDE.md`; this file is the list, not the record.

## Open

- [ ] **A review test that fails for the wrong reason still proves its finding.** `prove`
      refuses a command that timed out or could not run (return codes 124, 126, 127). A
      test file with an import error also exits non-zero, and becomes an acceptance test
      the fix phase cannot pass.
- [ ] **Benchmark 0.27.0 on pi 1.8.0.** The Qwen4-35B-A3B baseline ran styre 0.26.0 on pi
      1.0.4. Since then: the bash time limit, the reviewer's and curator's prompts, the cut
      memory, the rules line in every role's prompt, and pi 1.8.0 (6 of 6 interface
      scenarios pass on it, once each). One run of the four briefs measures them together.
- [ ] **`styre_gate` outlives a killed pi.** The tool starts each gate command in its own
      process group, and pi does not track it, so killing pi mid-gate leaves the command
      running until its own timeout (`--gate-timeout`, 900 seconds). pi's `bash` commands
      do stop with pi (checked on 1.0.4 and 1.8.0).
- [ ] **`strip-thinking.js` is not re-measured.** It was built for an MLX server whose
      template replayed earlier thinking. Not checked on oMLX 0.8.5 with Qwen4-35B-A3B.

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

- Harder interface scenarios (`evals/interface.py`). Every scenario passes 5/5, so they
  cannot tell two models apart, and none exercises a relay. Parked 2026-12-05: the
  Qwen4-35B-A3B baseline ran 12 relays on the real model and every phase committed.
- Spend and time budgets, a placeholder scan, parallel phases, run notifications, a queue
  of designs (the director chains runs, `skills/styre/DIRECTOR.md`).
- A preflight check of the model host (`/v1/models`): an unreachable host already stops the
  run at phase 1.
- **Not again without a new reason:** hidden held-out tests (built and removed as more
  complexity than they were worth); a model call outside a role runner, such as an ad-hoc
  escape hatch or a run narrative (`CLAUDE.md`, "Models only at fixed points"); a web viewer or live panel (`summarize` and the log are how a run
  is read).
