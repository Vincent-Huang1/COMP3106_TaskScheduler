# Demo Q&A cheat sheet

Answers for the 5-minute technical questions. Numbers are from `results/` (30 seeded
scenarios per size).

## Methods

**What is a state?** `(slot t, set of placed tasks C, category of the task in slot t-1, penalty g so far)`.
Successors: place any unplaced task that fits at slot t, or leave t empty. Unfinished tasks are
charged 6 × priority when the search reaches slot 20.

**Why is the heuristic admissible?** For each unplaced task, h adds the cheaper of (a) the lateness
it would have if it started right now, `2p·max(0, t + d − D)`, and (b) dropping it, `6p`. Every real
completion pays at least one of those for each task, because it can't start earlier than now. It
ignores competition for slots, day boundaries, preferences and switches, which can only add cost.
So h never overestimates.

**Why does A\* prove optimality?** It starts from greedy's schedule as an incumbent (upper bound),
prunes states with f ≥ incumbent, and stops when the lowest f in the frontier reaches the incumbent.
Since f is a lower bound on any completion, nothing cheaper can remain.

**Why is merging duplicates exact?** States with the same slot, placed set and last category face
the same future. Slots are filled left to right, so everything after t is empty in both, and the
only coupling between past and future is the switching penalty, which depends on the last category
only. Keep the lower g.

**Why does beam search group by slot, not depth?** One decision moves the clock 1 slot (skip) or up
to 3 (a long task). After k decisions, states can be at different times, and their f values aren't
comparable. We compare only states deciding about the same slot.

**Beam tie-breaking?** Lowest f, then more tasks placed, then lower g, then generation order
(deterministic). Ties are common early because h is 0 for tasks with far deadlines.

**Is beam search complete / optimal?** It always returns a complete legal schedule: skipping is
always a successor, so it reaches slot 20. It is not optimal. With unlimited width it becomes an
exact DP (tested). At most 20·w expansions.

**Is a wider beam always better?** Not guaranteed: a wider beam changes which states reach later
buckets. On our 90 weeks a wider beam was never worse.

**Why did beam w=10 fail on seed 12000?** It left Monday slot 2 empty so T2 (prefers late) avoids a
preference penalty. h ignores slot competition, so the wasted slot looked free. Later T9 had to be
dropped (43 vs optimal 27). w=20 and w=40 make the same mistake; only w=160 recovers the optimum.

**Greedy?** Earliest deadline first, slot by slot. Ties go to higher priority, then lower id. It
never drops a task by choice, and it ignores preferences and switching.

## Results / validation

**How do you know A\* is optimal?** It never timed out (slowest run 0.32 s), and an independent
exhaustive DP over (slot, placed set, last category) matched its penalty on all 90 weeks.

**How is the gap defined?** Planner penalty minus A\* penalty on the same week. We report the mean
absolute gap and the count of optimal weeks. A percentage gap is undefined when the optimum is 0.

**Seeds?** Task seed = 1000 × size + index. That keeps the sizes independent: the same seed
would make the 5-task week a prefix of the 8-task one. Interruption seed = task seed + 500.

**Why do A\* and beam leave more tasks unfinished than greedy (2.5 vs 1.9 at 12 tasks)?** Being late
costs 2·p per slot, so 3+ slots late costs ≥ 6·p, the same as dropping the task. The optimal plan
drops low-priority work so high-priority work is on time: on-time 73% vs greedy's 39%, late tasks
0.7 vs 5.4. This is a limitation of the weights. Fixes: hard deadlines, per-task drop costs.

**Why use beam if A\* is fast?** At this scale A\* is affordable. Beam gives a fixed effort bound,
while A\*'s expansions grow fast: mean 53 → 132 → 1,453 for 5/8/12 tasks, max 10,739. We didn't test
the scale where A\* times out (limitation).

**Ablation design?** Plan with the preference and/or switching weight set to 0, then score with
the full objective. Greedy is excluded because it ignores both terms. Removing preferences roughly
doubles off-period slots (8 tasks: 3.4 → 7.3). Removing switching more than doubles switches
(8 tasks: 0.9 → 2.0).

**Rescheduling design?** Replan at slot 8 (Wednesday). The past is frozen, two future available slots are
blocked, and each planner repairs its own plan. At 8 tasks the penalty rises by: greedy +10.9,
A\* +3.9, beam +4.3. Replanning takes < 2 ms. A\*'s rise can exceed beam's because A\*'s original plan was
optimal, so it can only get worse.

**Statistics?** 95% CI = ±1.96·s/√30. Greedy's differences are significant. Small beam-width
differences at 8 tasks are within noise.

**Limitations to volunteer:** scale (A\* never timed out); heuristic ignores slot competition;
hand-set weights; synthetic tasks with known durations; rescheduling has no stability cost; single
machine runtimes in Python.
