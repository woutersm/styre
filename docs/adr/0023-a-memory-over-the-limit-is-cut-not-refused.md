# A memory over the limit is cut, not refused

The curator's answer is checked against 4,000 characters. An answer over the limit gets one
retry that names how many bullets to remove. If the retry is still over, styre cuts it: the
last bullet of the section with the most bullets goes, one at a time, until it fits. The
curator is told to put the fact a later phase needs most first under each heading. An empty
answer, or one with no bullet to drop, still leaves the memory as it was (ADR 0021).

The model does not count characters. In the first benchmark with a curator (2026-12-05) 6
updates were refused at 4,043 to 4,513 characters after the retry, and one design's memory
stopped at its second phase of seven: the phases after it read nothing the later phases
learned. Replayed on that design with this rule, all 7 updates were accepted and 2 were cut,
by 3 bullets each.

The curator's prompt also changed what the memory holds: only what the tree and the design
do not show (a trap, a command, a convention, a decision). The memory before it listed file
locations, exports and test counts, which a search finds.

## Considered options

- Refuse and keep the old memory, as before: nothing is lost by a cut, and everything new is
  lost by the refusal.
- Raise the limit: the refusals come back a few phases later.
- The curator returns only new facts and styre drops the oldest: the size is exact, but the
  oldest facts are the traps every phase needs.
