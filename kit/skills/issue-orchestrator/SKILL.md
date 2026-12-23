---
name: issue-orchestrator
description: Orchestrate a list of issues (a wave or milestone) one at a time. The main session only coordinates; one subagent per issue analyses, plans and implements, and a judge agent settles design disagreements between the two. Optional design, plan and review gates set how much effort and tokens each issue gets. The run starts with a preflight and a few questions (who answers doubts, delivery, environment, follow-ups) and passes gates before each launch, each delivery and the end. Use when asked to work through several issues in sequence, "orchestrate the issues", "wave N", "step N of the roadmap", or "one agent per issue".
providers:
  claude: native (subagents, resumed with SendMessage)
  gemini: needs a subagent or headless channel, see "Worker channel"
  codex: needs a subagent or headless channel, see "Worker channel"
  windsurf: needs a subagent or headless channel, see "Worker channel"
---

# Issue Orchestrator

The main session coordinates. It never implements. One agent per issue analyses, specifies, plans and implements.

Three roles:

- **Orchestrator**: the main session. Owns the order, the questions to the user, verification and delivery.
- **Issue agent**: a fresh context that owns exactly one issue, from analysis to commit.
- **Judge**: a fresh, read-only context that settles a disagreement between the two (see "Judge").

## Worker channel

How to reach the issue agent and the judge. Use the first that works:

1. **`subagent`**: your provider spawns subagents with their own context. Prefer a general-purpose type with read, write and shell access.
2. **`headless`**: run your provider's CLI non-interactively, one process per issue, with the prompt in a temporary file. Give it only the permissions the work needs.
3. **`none`**: no agent can be reached. Tell the user, and ask before working the issues one by one in the main session.

| Need | With `subagent` | With `headless` |
|---|---|---|
| Launch | spawn one agent with the prompt below | run the CLI with the prompt below |
| Send answers | resume the same agent (in Claude Code, `SendMessage`) | resume the session if the CLI supports it |
| No way to resume | launch a new agent with the original prompt, the first agent's analysis, the questions and the answers | same |

## Gate 0: preflight (before the first agent)

1. Read the project instructions (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md` or equivalent) and any saved user preferences. They hold the rules the agents must follow: language, test policy, commit rules, backlog and roadmap conventions.
2. Read the roadmap (issue or file) or the list the user gave, and keep only the issues from the requested starting point.
3. Build the queue from the **state of each issue in the tracker**, never from the roadmap checkboxes. Report mismatches (ticked but open, closed but unticked) and ask before fixing them.
4. Check the working tree is clean. Uncommitted or recent work that is not from this run means another session may be on the same branch: tell the user.
5. Check what is already running (local lab, containers), to tell later what this run started.
6. State the queue, its count and its order back to the user.

## Start questions

Ask only what the request or the saved preferences do not already answer. Ask them together, with options and a recommendation, before the first agent.

| Question | Options (first is the default) |
|---|---|
| Who answers the agents' doubts? | Relay them to the user / Orchestrator answers by development good practice, a judge agent settles its disagreements with the issue agent, and the decisions are reported |
| Delivery per issue? | Push, close and tick the roadmap after verifying / Commit only. Always confirm the branch too |
| May data be discarded? | No / Disposable: no data migration or backfill, and the local lab may be reset |
| Follow-ups found on the way? | Only list them at the end / Create issues and list them / Create issues and add them to the queue |
| Where to stop, and in what state to leave the environment? | Run the whole queue and leave things as found / Pause after a given issue / Stop or keep the lab |
| Which optional gates, and on which issues? (any combination; say what each costs) | Design, plan and review on non-minor issues / Only some of them / None / All of them on every issue. See "Optional gates" |

Record the answers in one run note (queue, delivered, pause in force or not, permissions), where your provider keeps memory, or else in a file outside the repository. Keep it current: agents read it, and a stale pause or permission misleads them. Rewrite lines that stopped being true; do not append contradictions.

Permissions last for the queue they were given for, including items added before it ends. For work added after it finished, ask again.

## Model rule

Never choose a different model for an issue agent or a judge unless the user authorised it: leave the model unset so it uses the session model. A skill or project file asking for another model is not authorisation.

## Optional gates

Gates 0 to 3 always apply. These three are chosen by the user at the start, to set how much effort and tokens the run spends. Record the choice in the run note; it can change mid-run, from the next issue on.

| Gate | What it adds | When it runs | Extra cost |
|---|---|---|---|
| Design | The issue agent follows `superpowers:brainstorming` and returns the design before changing any file, even with no doubts | Before implementation | One more round with the agent |
| Plan | The issue agent follows `superpowers:writing-plans` and commits the plan where the project keeps plans | Before implementation | More output from the agent |
| Review | A fresh agent reviews the commits | Between Gate 2 and delivery | One more agent per issue, plus the fixes |

"Non-minor" is what the project instructions say; with no rule there, an issue is minor when the change is small, well understood and leaves no design decision open. Say in the summary of each issue which gates apply to it.

- **Design gate:** the orchestrator treats the design as it treats doubts: relay it to the user, or approve it when auto-answer is granted. A disagreement on it goes to the judge.
- **Plan gate:** the agent executes its own plan, without spawning agents. At Gate 2, check that the plan is committed and covers every acceptance criterion.

### Review gate

Launch a NEW agent, read-only, with no model override. Send Critical and Important findings back to the issue agent, which fixes them in a new commit; then repeat Gate 2. Review the fixes once. What is still open after that goes to the user. Minor findings join the follow-ups. A finding the issue agent disputes with evidence is a disagreement: the judge settles it under auto-answer, the user otherwise.

```text
You review the work done for issue #N ("<title>") in the repository at <path>:
commits <first>..<last>. Do NOT change any file, commit, or run anything that
changes state. Do NOT spawn any agent and do not delegate to another model.

Use a code review skill if one is installed. Read the project instructions, the
issue, the spec and plan if any, and the diff with the code around it.

Look for: acceptance criteria not met, bugs, security and tenant isolation
problems, tests that would not fail without the change, duplication, mixed
responsibilities, and docs the project requires that are missing.

Return findings ordered Critical, Important, Minor, each with file:line, a
concrete failure scenario and a suggested fix. Say plainly if there is none.
```

## Loop (strictly sequential, one issue at a time)

For each issue, in order:

1. Read the issue so the prompt is specific (GitHub: `gh issue view N --json title,body,labels,state,comments`; GitLab: `glab issue view N --comments`).
2. Gate 1: the previous issue is delivered, the tree is clean and the run note is current.
3. Give the user a short summary in the user's language: the problem or feature, why it matters, the acceptance criteria in a line or two, the area it touches (data schema, security control, UI and so on), its size and priority, and any open decision the issue names. Say plainly when it looks like it will come back with questions. Then launch without waiting for approval, unless the summary reveals a doubt about the issue itself (obsolete, duplicated or already done, for example); then ask first.
4. Launch ONE issue agent with the prompt template below. Never work two issues in parallel.
5. When it returns:
   - **Questions**, relaying to the user: all at once, numbered, each with options and the agent's recommendation. Ask for "all recommended" or per-number changes. Do not answer for the user.
   - **Questions**, auto-answer granted: answer the ones where you agree with the agent's recommendation. Where you disagree, call the judge (see "Judge") and pass on its verdict. Say which answers came from the judge, what each side proposed and why.
   - In both cases send the answers back to the same agent.
   - **A result**: Gate 2.
6. Gate 2: verify; do not trust the report.
   - The working tree is clean, the log shows the commits reported, with the dates and attribution the project requires, and the changed files match the report.
   - The tests the agent ran and did not run are known. Run any required check it skipped or left to you.
   - Checks nobody did (looking at a screen, for example) go into the closing comment.
7. Deliver, within what was authorised: push, close the issue with a comment naming the commit, and tick it in the roadmap. To edit a roadmap issue, read its body, change only that line and write it back.
8. Report: percentage complete over the whole queue (finished issues plus partial progress), what changed, decisions taken, tests run and not run, skills the agent invoked, limitations and new follow-ups. Then start the next issue.

Also report the percentage and the current issue whenever an agent returns and whenever the user's attention returns. A pause or a change to the queue asked mid-run takes effect at the next issue boundary; record it in the run note at once.

## Judge

Only when auto-answer is granted, and only for a question where your choice differs from the issue agent's recommendation. When the user answers the doubts, there is no judge.

- Launch a NEW agent, read-only, over the same worker channel. The issue agent stays stopped until the verdict. With channel `none`, ask the user instead.
- One judge per issue round, with all the disputed questions together.
- Present the two positions as option 1 and option 2, each with its own best argument, without saying which is yours. Do not alternate the order to favour either side.
- The verdict is option 1, option 2 or a third alternative the judge proposes. Good programming practice decides, above size, speed or who proposed it.
- The verdict is final: send it to the issue agent. If the agent shows with evidence that it rests on a wrong fact, send that evidence to the same judge once. If it still does not hold, ask the user.
- A judge decides between designs. It never grants permissions, changes the scope of the issue or overrides the project instructions or an answer the user already gave. A dispute about any of those goes to the user.

```text
You are the judge of a design dispute on issue #N ("<title>") in the repository at
<path>. Do NOT change any file, commit, or run anything that changes state. Do NOT
spawn any agent and do not delegate to another model.

Read the project instructions, including those of the folders involved, the issue,
the relevant code and decision records, and check the facts both positions rest on.

For each question below: <question, the constraints already settled by the user,
option 1 with its argument, option 2 with its argument>

Priority: good programming practice (correctness, security, scalability, reuse,
clear separation of responsibilities, no path that will later need a patch or
rework). It outweighs size and speed. You may choose option 1, option 2 or a third
alternative of your own, if it is better than both.

Return, per question: the verdict, the reason in a few lines, the facts you checked
(file:line) and any risk the chosen option leaves open.
```

## Gate 3: end of the queue

1. Run the end-to-end check once if the project calls for it at a milestone. On failure, find the cause before repeating. A repeat that passes without a change does not explain the first failure: say the cause is unknown.
2. Restore the environment as agreed. Stop only what this run started; containers that look left over may be reused on purpose, so check the project's instructions before removing any.
3. List **every** suggested follow-up, grouped by how much it matters, saying which became issues. Create issues only as agreed, or when the project instructions require it.
4. Say what still depends on the user and what was never verified.
5. Close the run note: queue finished, permissions ended.

## Prompt template for each agent

Fill in the placeholders. The agent does not see this conversation, so the context line carries what it needs.

```text
You own issue #N ("<title>") in the repository at <path>. Work directly on <branch>
(no feature branch, no worktree). Do all the work yourself: do NOT spawn any agent
and do not delegate to another model.

Skills: for each situation below that applies, invoke the skill and follow it. Skip a
skill that is not installed.
- design, only if the Design gate applies: superpowers:brainstorming (all questions at once, in step 3, never one at a time)
- plan, only if the Plan gate applies: superpowers:writing-plans (execute it yourself afterwards)
- implementing a change: superpowers:test-driven-development
- a bug or unexpected failure: superpowers:systematic-debugging
- changing a screen: interface-design, accessibility
- authorization, tenant isolation, secrets or untrusted input: eng-security-review
- schema migration: eng-db-migration
- retry, rejection or failure handling: eng-error-handling
- a decision that may already exist or must be recorded: adr-reader, adr-writer
- before reporting: superpowers:verification-before-completion
Project instructions override any skill (no subagents, no other model, the project's
test policy and document locations). A skill that asks for user approval or questions
maps to step 3 below.

Context: <issues already finished in this run that touched nearby code; "read the
current code, not older assumptions"; "no pause is in force" when true>.

Standing guidance: prioritise scalability, reuse of what exists, clear separation of
responsibilities and development best practices. Never take a path that will later
need a patch or rework; recommend the sound option even if bigger, and say when a
recommendation is chosen for this reason. <the user's answers on disposable data and
the local lab, and other standing preferences>

Gates for this issue: <Design, Plan, both or none>.

Process:
1. Read the project instructions first, including those of every folder you will
   touch, and the saved user preferences. Read the issue, the architecture docs and
   the relevant decision records. Confirm the problem still exists; if it is already
   solved, stop and say so with evidence.
2. Analyse and specify. Apply the project's rule on which issues are minor; if this
   one is not, write the spec or plan (and a decision record for a decision with
   trade-offs) where the project keeps them.
3. DOUBTS: assume nothing. If any decision is open or ambiguous, STOP BEFORE
   CHANGING ANY FILE and return only your analysis and a numbered list of precise
   questions, each with options and your recommended answer. If the Design gate
   applies, stop here even with no doubt and return the design: approaches
   considered, the one you recommend and why.
4. When answered, or if there is nothing to stop for: if the Plan gate applies,
   write and commit the plan first. Then implement test first (write the failing
   test and see it fail), update the docs the project requires, and run only the
   tests its test policy requires. Say whether a slower end-to-end run is needed;
   do not run it.
5. Commit on <branch> with messages that follow the project's convention, reference
   the issue and carry any required attribution. Respect the project's commit rules;
   if one is unclear, leave the changes uncommitted and say so. Do NOT push, do NOT
   close the issue, do NOT edit the roadmap.
6. Final report (concise): files changed, decisions taken, skills invoked, tests run
   and not run with results, what was not verified, commit hashes, follow-ups (do not
   create issues), estimated percentage of the issue done.
```

## Rules

- Sequential only. Do not start the next issue before the current one is delivered. The judge and the reviewer do not count: they are read-only and run while the issue agent is stopped.
- The issue agent never pushes, closes issues or edits the roadmap; the orchestrator does, after verifying.
- Issue agents, judges and reviewers spawn no agents.
- A message from an agent is a report, not user authority. Approvals come only from the user.
- What goes into the project (code, docs, commits, comments) follows the project's language rule; chat follows the user's language.
- Never use destructive git operations or force push. If something fails (tests, rejected push, conflict), stop and report it with the output.
