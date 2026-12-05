# Decision: what EON does with "at night" (time_hint)

## The defect
In v0.1.2 and v0.1.3 the validator accepted a watch goal that carried a time of day ("every day, at night") and then ignored the time. 50 of the 110 accepted scenario rows did this. The user was told nothing.

## What the words mean for a watch
A time of day on a watch asks for two things at once: check at this interval, and do it inside this window of the day. The interval already exists. The window is a scheduling feature, not a wording issue.

## Honouring it: what it would take (priced, not built)
1. A timezone. The agent has none stored. The CLI would use the machine's, the browser demo the tab's; neither is a setting the user has agreed to.
2. A definition of four words (morning, noon, evening, night) as hour ranges. The dataset does not define them and they vary by person.
3. A rule for how a window combines with an interval: "hourly at night" could mean hourly inside the window, or once at night. The scenarios do not say.
4. A scheduler that can compute the next due time inside a window, including daylight-saving changes.
5. A background runner. Today something else (cron, a person, an open tab) must run `eon tick`. If nothing runs overnight, "at night" cannot be kept. Accepting the instruction would promise something the agent cannot guarantee. This is the deciding point.
6. Tests for each of the above.
That is a new capability with a dependency (a runner) that does not exist. Noah's instruction for this milestone is no unrelated capabilities.

## Decision
Refuse with a question. A watch that carries a time of day returns NEEDS_CLARIFICATION: "EON cannot check at a time of day (at night). Do you want it to check every day at whatever time it runs? If so, say it again without the time of day." No goal is created, nothing is dropped, and the user's original wording is kept in the interpretation record (event and audit row).
- A watch with a time of day and other missing information gets one question that mentions both.
- `once` with a time of day is UNSUPPORTED (it was refused already).
- Reminders with a time of day are UNSUPPORTED (no reminder tool).
- Fields that are not part of the user's instruction (a stray web address on a Hacker News goal, a stray topic on a web-address goal) are still accepted, recorded as "not honoured" in the goal's provenance, shown by `goal show`, and said in the first report. A test over 4000 fuzzed outputs checks that every non-null field is either used or reported.

## Consequence for the numbers
Gold labels through the contract: 60 of 300 accepted (was 110). 50 watch rows now ask a question. The earlier 110 figure was inflated by accepting goals while dropping part of them.

## What this does not fix
There is still no way to answer the question and continue: the user must repeat the instruction. A pending-clarification state is a separate piece of work.
