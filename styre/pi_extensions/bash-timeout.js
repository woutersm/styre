// Give every `bash` call a time limit.
//
// pi's bash tool takes an optional `timeout` in seconds and has no default, so a command
// that never returns holds the phase until styre's idle watchdog fires: a hanging
// `uv run python` probe once held a run for 2 hours. Here a call that names no timeout gets
// BASH_DEFAULT_S, and one that names a longer time than BASH_MAX_S gets BASH_MAX_S. pi stops
// the command and tells the agent it timed out.
//
// The default is short because a hung command teaches nothing while it hangs: on 2026-12-06
// ten `pytest` calls in a row each waited out a 600-second default, 100 minutes of one phase.
// A command known to be slow names its own timeout.
//
// `styre_gate` is not a bash call: the gate keeps its own timeout (`--gate-timeout`).

export const BASH_DEFAULT_S = 120;
export const BASH_MAX_S = 600;

export function limit(input) {
  const asked = Number(input?.timeout);
  if (!(asked > 0)) input.timeout = BASH_DEFAULT_S;
  else if (asked > BASH_MAX_S) input.timeout = BASH_MAX_S;
  return input;
}

export default function bashTimeout(pi) {
  pi.on("tool_call", (event) => {
    if (event.toolName === "bash" && event.input) limit(event.input);
    return undefined;
  });
}
