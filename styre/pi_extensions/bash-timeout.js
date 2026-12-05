// Give every `bash` call a time limit.
//
// pi's bash tool takes an optional `timeout` in seconds and has no default, so a command
// that never returns holds the phase until styre's idle watchdog fires: a hanging
// `uv run python` probe once held a run for 2 hours. Here a call that names no timeout, or a
// longer one, gets BASH_TIMEOUT_S. pi stops the command and tells the agent it timed out, so
// the agent can run it in parts.
//
// `styre_gate` is not a bash call: the gate keeps its own timeout (`--gate-timeout`).

export const BASH_TIMEOUT_S = 600;

export function limit(input) {
  const asked = Number(input?.timeout);
  if (!(asked > 0) || asked > BASH_TIMEOUT_S) input.timeout = BASH_TIMEOUT_S;
  return input;
}

export default function bashTimeout(pi) {
  pi.on("tool_call", (event) => {
    if (event.toolName === "bash" && event.input) limit(event.input);
    return undefined;
  });
}
