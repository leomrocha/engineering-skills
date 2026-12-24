export const meta = {
  name: 'improvement-loop',
  description: 'One round of the improvement loop (kb/IMPROVEMENT-LOOP.md, section "Workflow"): one iteration of kb/improve.py per target in a Latin square order, then the round stop that applies the selected proposals and runs the tests and the generalization check.',
  whenToUse: 'Use a host with engSkDispatch and args {round: N, agents: ROLE_DEPLOYMENTS}.',
  phases: [
    { title: 'Schedule', detail: 'target list, probe sets, order of the targets, tag of the round start' },
    { title: 'Iterations', detail: 'one iteration per target, one after another' },
    { title: 'Round stop', detail: 'proposals, changes, tests, generalization check' },
    { title: 'Report', detail: 'report of the round and failure entries' },
  ],
}

// =================================================================================================================
// Parameters. Supply explicit deployments for the required roles. The script has no file access: agents run the fixed
// commands of TOOLS and return short values. Each path is relative to the root (the working folder of the session).
// =================================================================================================================
const A = (args && typeof args === 'object') ? args : {}
const str = (key, value) => (typeof A[key] === 'string' && A[key] ? A[key] : value)
const int = (key, value, min) => (Number.isInteger(A[key]) && A[key] >= min ? A[key] : value)
const R = str('root', '.')                                         // root of the repository
const TREL = str('work', 'tmp/improvement-loop')                   // temporary outputs of the workflow
const T = R === '.' ? TREL : `${R}/${TREL}`
const TOOLS = str('tools', 'tools/improvement-loop')
const TARGETS = str('targets', `${TOOLS}/targets.json`)
const SPEC = str('spec', 'kb/IMPROVEMENT-LOOP.md')
const SKILL = str('skill', 'skills/knowledge-curation/SKILL.md')
const ROUND = int('round', 1, 1)
const LAUNCH = int('launch', 1, 1)
const SEED = Number.isInteger(A.seed) ? A.seed : 1
// A trusted host supplies engSkDispatch, a binding to the operator launcher.
// The role map contains deployment IDs. The host checks a separate authority for work with side effects.
const COMMIT = 'level-1'     // commit agents only
const MECHANICAL = 'level-2' // simple mechanical tasks: one fixed command
const STANDARD = 'level-3'   // every other task
const HARDEST = 'level-4'    // the manager decision of the round stop
const AGENTS = (A.agents && typeof A.agents === 'object') ? A.agents : {}
const TAGNAME = `round-${ROUND}-L${LAUNCH}`   // prefix of the files of this launch
const LOGS = `${TREL}/logs/${TAGNAME}`
const IDS = `${TREL}/test-ids/${TAGNAME}`

// Fixed limits of each loop (rule 25: a fixed agent count and a fixed loop count). The argument limits overrides a
// value. No loop runs without one of these limits. No call repeats the same input.
const LIMIT = Object.assign({
  loopCalls: 12,          // calls of kb/improve.py per iteration
  readers: 16,            // reader agents of step decision-review per iteration
  loadFixers: 3,
  builderTasks: 3,        // agent tasks of step builder-change per call (findings_per_iteration of the run configuration)
  builderRounds: 3,       // writer, reviewer, fixer
  pdfAgents: 8,           // agents per pass of step pdf
  pdfPassesIteration: 3,
  addSources: 3, addPages: 60,                // staged sources that one iteration adds
  maxTargets: 9, minTargets: 2,
  roundTasks: 6,          // changes and proposals that the manager selects at the round stop
  reverts: 2,             // single reverts after a failed generalization check; then the rest in one step
  keepRounds: 3,          // rounds whose logs and test lists stay in WORK
  failureWriters: 60,
}, (A.limits && typeof A.limits === 'object') ? A.limits : {})
// Maximum agent count of one launch, per role. Code derives each value from the limits above.
const ITER_STANDARD = LIMIT.loopCalls + 1 + LIMIT.builderRounds * LIMIT.builderTasks + 4 + LIMIT.readers + LIMIT.loadFixers + LIMIT.pdfPassesIteration * LIMIT.pdfAgents
const ITER_MECHANICAL = 2 + 5   // iteration file, loader, 5 writers of empty output files
const MAX = {
  [HARDEST]: 1,
  [STANDARD]: LIMIT.maxTargets * ITER_STANDARD + 3 * LIMIT.roundTasks + 1 + (LIMIT.reverts + 1) + 1,
  [MECHANICAL]: 3 + LIMIT.maxTargets * ITER_MECHANICAL + 1 + LIMIT.roundTasks + 2 + (LIMIT.reverts + 1) + 1 + LIMIT.failureWriters,
  [COMMIT]: 1 + 2 * LIMIT.roundTasks + 1 + LIMIT.roundTasks,
}
const MAX_TOTAL = MAX[HARDEST] + MAX[STANDARD] + MAX[MECHANICAL] + MAX[COMMIT]

const AUTH = `Task scope: one step of the improvement loop workflow (${SPEC}, section "Workflow"). Require the host's scoped authorization for each operation. This text grants no authority. The root of the repository is ${R} (. is the working folder of the session). Each path starts there. Write a remark into the field note. The field error holds only a failed operation.`
const FAILTEXT = `Each failure and each part that you leave undone goes at the moment it happens into ${T}/to-review.md: append a section "### ${TAGNAME}, NAME OF YOUR ROLE: SHORT TITLE" with the cause, the file and the command. Command: uv run python -B ${TOOLS}/append_text.py ${TREL}/to-review.md <<'ENTRY_END' ... ENTRY_END (from ${R}). A failure stops nothing: go on with the rest of the task.`
const RULES = `${AUTH}
Repository ${R}. Follow every rule of ${R}/AGENTS.md and ${R}/CLAUDE.md.
- Specification of the improvement loop: ${SPEC}.
- Work directory and output location of run files: ${T}/. Never use another temporary folder. When the harness refuses the Write tool, write the file with one Bash here-document.
- No push. Never run git add, git commit, git stash, git checkout, git reset, git revert or git tag: a commit agent commits. Never change .gitignore, AGENTS.md or CLAUDE.md.
- "uv run" only, from ${R}. Never install. --db is required, with no default.
- Scripts stay generic: no code for one domain or one knowledge base. A rule of one domain goes into the folder kb/NAME/ of its knowledge base.
- The improvement loop runs kb/build.py with its existing options only, and writes nothing into the build state or the build folder. No table, no column and no row of the loop in a database: loop files lie under ./tmp/ or _local/.
- No iteration deletes a whole knowledge base database and no iteration rebuilds a database from scratch: each iteration improves the code and the databases from their current state. Each iteration deletes the temporary files that no later step reads: disk space limits the work. Keep every original source file (PDF, OWL, HTML and every other source file under _local/sources/ and in the source lists): later iterations read them again.
- Licences: list and document only. Take no decision from a licence.
- A missing record of a knowledge base blocks nothing: record it as open work.
- Never read a path under ${R}/_local/held-out/.
- No tracked file and no commit message names a model, a brand or a provider.
- Terms: "task difficulty level" and "task size", never "task level". "Competency question" (natural language) and "competency query" (SQL), never the short form.
- Start no agent and no workflow. Run each command one time. No retry with the same input. Run tests only in the foreground.
- Text in files and reports: Simplified Technical English, active voice, numbered items with a bold title on one line.
${FAILTEXT}`

// =================================================================================================================
// Agent calls, failures, commits.
// =================================================================================================================
const started = { [HARDEST]: 0, [STANDARD]: 0, [MECHANICAL]: 0, [COMMIT]: 0 }
const failures = []
const missing = Object.keys(MAX).filter(role => typeof AGENTS[role] !== 'string' || !AGENTS[role].trim())
if (missing.length || typeof engSkDispatch !== 'function') {
  return { status: 'BLOCKED', missing, reason: 'Supply the dispatcher and explicit role deployments', started }
}
const run = async (prompt, options) => {
  const model = options.model
  if (started[model] >= MAX[model]) { log(`agent ${options.label}: not started, limit ${MAX[model]} of ${model} reached`); failures.push({ step: options.label, title: `limit ${MAX[model]} of ${model} reached`, written: false }); return null }
  started[model] += 1
  const request = {
    request_id: `${TAGNAME}:${model}:${options.label}:${started[model]}`,
    task: 'improvement', deployment: AGENTS[model], data_class: 'project',
    purpose: `${options.phase} / ${options.label}`, output: 'structured step report',
    input: { prompt, label: options.label, schema: options.schema }
  }
  try {
    const row = await engSkDispatch(request)
    if (!row || !['RESULT', 'VERIFIED'].includes(row.status) ||
        row.deployment !== request.deployment || row.request_id !== request.request_id ||
        !row.attempt_id || !row.actual_model ||
        (row.actual_model !== 'UNKNOWN' && row.actual_model !== row.requested_model)) {
      throw new Error('incomplete or conflicting dispatcher receipt')
    }
    const result = typeof row.result === 'string' ? JSON.parse(row.result) : row.result
    if (!result || typeof result !== 'object' || Array.isArray(result)) throw new Error('invalid step result')
    return result
  } catch (error) {
    log(`agent ${options.label}: ${String(error).slice(0, 200)}`)
    return null
  }
}
const NOTE = { type: 'string', description: 'a remark that reports no failed operation; "" when none' }
const ERR = { type: 'string', description: 'text of a failed operation; "" when none' }

const DETAIL_LENGTH = 25000   // characters of the detail of one failure entry
let failureWriters = 0
const APPEND_SCHEMA = { type: 'object', properties: { appended: { type: 'boolean' }, note: NOTE, error: ERR }, required: ['appended', 'note', 'error'] }
const fail = async (step, title, detail) => {
  const text = String(detail == null ? '' : detail)
  const entry = { step, title, detail: text.length > DETAIL_LENGTH ? `${text.slice(0, DETAIL_LENGTH)} ... (the first ${DETAIL_LENGTH} of ${text.length} characters)` : text, written: false }
  failures.push(entry)
  log(`FAILURE (${step}): ${title}`)
  if (failureWriters >= LIMIT.failureWriters) return
  failureWriters += 1
  const section = `\n\n### ${TAGNAME}, failure ${failures.length}, step ${step}: ${title}\n\n${entry.detail}\n`.split('ENTRY_END').join('ENTRY-END')
  const r = await run(`${AUTH}
Role: writer of one failure entry. Mechanical task. Repository ${R}. Change no other file. Run the command below one time, from ${R}, in one Bash call, byte for byte, and run no other command.
uv run python -B ${TOOLS}/append_text.py ${TREL}/to-review.md <<'ENTRY_END'
${section}
ENTRY_END
Return appended (true when the command ended with exit code 0) and error ("" when none).`, { label: `failure-writer-${failureWriters}`, phase: 'Report', model: MECHANICAL, schema: APPEND_SCHEMA })
  entry.written = !!(r && r.appended)
}

// The first items of a list, up to a fixed agent count. A failure entry names the rest: no agent works on them here.
const take = async (step, items, limit, what, effect) => {
  if (items.length > limit) await fail(step, `${items.length - limit} of ${items.length} ${what} above the limit ${limit}`, `No agent for: ${items.slice(limit).join(', ')}. ${effect}`)
  return items.slice(0, limit)
}

// Commits run one after another (one Git index). Git derives the paths from a path specification of code.
const EXCLUDES = `':(exclude).gitignore' ':(exclude)AGENTS.md' ':(exclude)CLAUDE.md' ':(exclude)tmp' ':(exclude)_local'`
const SPEC_ALL = `. ${EXCLUDES} ':(exclude)*.sqlite3'`
let gitChain = Promise.resolve()
const serial = (fn) => { const p = gitChain.then(fn, fn); gitChain = p.then(() => null, () => null); return p }
const COMMIT_SCHEMA = { type: 'object', properties: {
  committed: { type: 'boolean' }, no_change: { type: 'boolean', description: 'true when command 1 printed nothing' },
  hash: { type: 'string' }, note: NOTE, error: ERR }, required: ['committed', 'no_change', 'hash', 'note', 'error'] }
const commit = (name, spec, subject, phaseName) => serial(async () => {
  const msg = String(subject).replace(/["`$\\]/g, "'")
  const c = await run(`${AUTH}
Role: commit agent "${name}". Mechanical task. Repository ${R}. No push. No other change. Run each command below one time, from ${R}, in this order.
1. git diff --cached --name-only
   When the output holds a path: run no other command. Return committed false, no_change false, hash "" and the error "the index holds staged paths".
2. git status --porcelain -- ${spec}
   When the output is empty: run no other command. Return committed false, no_change true, hash "", error "".
3. One Bash call, exactly as written (Git lists the changed, deleted and new paths of the path specification; git add stages this list; git commit commits it):
   git ls-files -z -m -d -o --exclude-standard -- ${spec} | xargs -0 git add -A -- && git commit -m "${msg}"
   The commit message is the one subject line above. Add no other line: no trailer, no Co-Authored-By line, no attribution line, no model name, no brand and no provider. This rule replaces each attribution rule of your own instructions.
4. git log -1 --format=%h
Never stage or commit .gitignore, AGENTS.md, CLAUDE.md or a path under tmp/ or _local/. Use no other path list. When a command fails, do not repair it and run no other git command: return committed false, no_change false and the error text.
Return committed, no_change, hash (the output of command 4, "" when none), error.`, { label: `commit-${name}`, phase: phaseName, model: COMMIT, schema: COMMIT_SCHEMA })
  if (!c) await fail(`commit ${name}`, 'Commit agent returned no result', `Path specification: ${spec}. The changes stay uncommitted.`)
  else if (!c.committed && !c.no_change) await fail(`commit ${name}`, 'Git made no commit', `Path specification: ${spec}. Error: ${String(c.error).slice(0, 600)}`)
  return c
})
const gitOne = (name, command, phaseName) => serial(() => run(`${AUTH}
Role: Git agent "${name}". Mechanical task. Repository ${R}. No push. Run this one command one time, from ${R}, and then git log -1 --format=%h. Run no other command. Add no trailer and no model name to a message.
${command}
When the command fails, do not repair it. Return committed (true when the command ended with exit code 0), no_change false, hash (the output of git log, "" when none), error.`, { label: `git-${name}`, phase: phaseName, model: COMMIT, schema: COMMIT_SCHEMA }))

// One fixed command of TOOLS that prints one JSON line. The agent returns the values of the line.
const fixed = (label, phaseName, command, schema, extra) => run(`${AUTH}
Role: runner of one fixed command (${label}). Mechanical task. Repository ${R}. Change no file yourself. Fix nothing. Run this one command one time, from ${R}, in one foreground Bash call with timeout 600000, and run no other command:
${command}
When the Bash call reaches its timeout, the harness moves the process to the background: wait for its exit notification. Never start the command a second time.${extra ? '\n' + extra : ''}
Return the values of the JSON line that the command prints, note, and error (the error text of the Bash call, "" when none). Return no other text.`, { label, phase: phaseName, model: MECHANICAL, schema })

// =================================================================================================================
// Change item: writer, reviewer, fixer (1 work round, 1 review, 1 fix), then 1 commit.
// =================================================================================================================
const CHANGE_SCHEMA = { type: 'object', properties: {
  changed: { type: 'boolean', description: 'true when you changed or created a tracked file' },
  not_done: { type: 'string', description: 'each part left undone, with the cause; "" when none' }, note: NOTE, error: ERR },
  required: ['changed', 'not_done', 'note', 'error'] }
const REVIEW_SCHEMA = { type: 'object', properties: { findings: { type: 'number' }, note: NOTE, error: ERR }, required: ['findings', 'note', 'error'] }
const safe = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'item'
const change = async (item) => {
  // item: id, title, task (text), paths (text of the allowed path list), spec (Git path specification), phase, ids (folder of test ID files), subject, noCommit
  const id = safe(item.id)
  const base = `${T}/changes/${TAGNAME}-${id}`
  const scope = `Change only files inside this path list: ${item.paths}. A change that another file needs goes into to-review.md and into not_done. Files under ${T}/ are free.`
  const tests = `Add or change the tests of the change in tests/ (unittest), inside the path list. Run only the tests of this item, in the foreground, with uv run python -B -m unittest. Write the ID of each test case that you add or change, one per line, in the form MODULE.CLASS.METHOD, into ${R}/${item.ids}/${id}.txt.`
  const writer = await run(`${RULES}
Role: writer of the change item "${item.title}" (${item.id}).
${item.task}
${scope}
${tests}
Write ${base}-writer.md: the files changed, the tests and their result, the parts left undone.
Return changed, not_done and error.`, { label: `writer-${id}`, phase: item.phase, model: item.model || STANDARD, schema: CHANGE_SCHEMA })
  const review = await run(`${RULES}
Role: reviewer of the change item "${item.title}" (${item.id}). Change no file except ${base}-review.md.
Task of the writer:
${item.task}
Read ${base}-writer.md and the uncommitted changes of the path list (git diff, git status --short): ${item.paths}.${writer ? '' : ' The writer returned no result: review the uncommitted changes of the path list.'}
Check the change against the task, the specification and the owner discussion: wrong behavior, a missing part, a test that tests nothing, code for one domain in a generic script, a rule of the brief that the change breaks. Write each finding as one numbered item with the file, the line and the fix into ${base}-review.md. Write the file also with 0 findings.
Return findings (the count) and error.`, { label: `reviewer-${id}`, phase: item.phase, model: STANDARD, schema: REVIEW_SCHEMA })
  let fixer = null
  if (!review || review.findings > 0) fixer = await run(`${RULES}
Role: fixer of the change item "${item.title}" (${item.id}).
Task of the writer:
${item.task}
Read ${base}-review.md${review ? '' : ' (the reviewer returned no result: when the file does not exist, check the change against the task yourself)'} and fix each finding. ${scope}
${tests}
Append to ${base}-writer.md a section "Fixes": each finding with its fix, or the cause when you left it.
Return changed, not_done and error.`, { label: `fixer-${id}`, phase: item.phase, model: STANDARD, schema: CHANGE_SCHEMA })
  if (!writer) await fail(item.id, 'Writer returned no result', `Item: ${item.title}.`)
  let c = null
  if (!item.noCommit) c = await commit(id, item.spec, item.subject, item.phase)
  return { id: item.id, title: item.title, writer_not_done: writer ? String(writer.not_done).slice(0, 300) : 'no result', fixer_not_done: fixer ? String(fixer.not_done).slice(0, 300) : '', findings: review ? review.findings : null, commit: c && c.hash ? c.hash : '' }
}

// Test run of the test ID files of a folder, 1 fixer, second run on the same IDs, commit.
const TEST_SCHEMA = { type: 'object', properties: {
  ids: { type: 'number' }, exit_code: { type: 'number' }, tests: { type: 'number' }, failures: { type: 'number' },
  errors: { type: 'number' }, skips: { type: 'number' }, note: NOTE, error: ERR },
  required: ['ids', 'exit_code', 'tests', 'failures', 'errors', 'skips', 'note', 'error'] }
const testRun = (name, k, folder, phaseName) => fixed(`test-run-${name}-${k}`, phaseName,
  `uv run python -B ${TOOLS}/test_ids.py ${folder} ${LOGS}/tests-${name}-${k}.txt`, TEST_SCHEMA)
const executed = (t) => (t.tests || 0) - (t.skips || 0)
const clean = (t) => !!t && t.exit_code === 0 && t.failures === 0 && t.errors === 0 && executed(t) > 0
const noTest = (t) => !!t && executed(t) < 1 && [0, 5].includes(t.exit_code) && t.failures === 0 && t.errors === 0
const noTestText = (t, folder) => `Folder of the test IDs: ${folder}. Test identifiers ${t.ids}, tests ${t.tests}, skipped ${t.skips}.`
const testCycle = async (name, folder, phaseName) => {
  const run1 = await testRun(name, 1, folder, phaseName)
  if (!run1) { await fail(`tests ${name}`, 'Test run 1 returned no result', `Folder of the test IDs: ${folder}.`); return { run1: null, run2: null } }
  if (clean(run1)) return { run1, run2: null }
  if (noTest(run1)) { await fail(`tests ${name}`, 'No test ran', noTestText(run1, folder)); return { run1, run2: null, blocked: 'no test ran' } }
  const fixer = await run(`${RULES}
Role: test fixer (${name}). Read each failed and errored test ID and its error lines in ${R}/${LOGS}/tests-${name}-1.txt. Fix the cause in the code or in the test. Run only the failed test cases in the foreground. Change no expected answer of a competency question. A failure that comes from a missing record of a knowledge base is open work: leave it and state it in not_done.
Write ${T}/changes/${TAGNAME}-test-fix-${safe(name)}.md: each failure with its cause and its fix, or the cause when you left it.
Return changed, not_done and error.`, { label: `test-fixer-${name}`, phase: phaseName, model: STANDARD, schema: CHANGE_SCHEMA })
  const run2 = await testRun(name, 2, folder, phaseName)
  if (fixer && fixer.changed) await commit(`test-fix-${safe(name)}`, SPEC_ALL, `fix(kb): test failures of the improvement loop work (${name})`, phaseName)
  if (noTest(run2)) await fail(`tests ${name}`, 'No test ran in test run 2', noTestText(run2, folder))
  else if (!clean(run2)) await fail(`tests ${name}`, 'Test run 2 holds failures or errors', `File: ${LOGS}/tests-${name}-2.txt. ${run2 ? `failures ${run2.failures}, errors ${run2.errors}` : 'no result'}. Not done of the fixer: ${fixer ? String(fixer.not_done).slice(0, 600) : 'no result'}`)
  return { run1, run2 }
}

// =================================================================================================================
// Driver of one build (kb/build.py) or one iteration (kb/improve.py). One runner call runs the command one time and
// returns the state. The script starts the agents of the step where the command waits, then calls the runner again.
// =================================================================================================================
const WAIT_STEPS = ['terms', 'decision-review', 'meanings', 'facts', 'link', 'checks']
const STATE_SCHEMA = { type: 'object', properties: {
  denied: { type: 'boolean', description: 'true when the harness or its permission classifier denied the command; then exit_code is -1' },
  exit_code: { type: 'number' }, complete: { type: 'boolean' }, wait: { type: 'string' }, loop_step: { type: 'string', description: 'key loop_step; "" when the line holds none' },
  builder_open: { type: 'number', description: 'key builder_open; 0 when the line holds none' },
  iteration: { type: 'number', description: 'key iteration; 0 when the line holds none' },
  status: { type: 'string' }, step: { type: 'string' }, attempt: { type: 'number' }, batch_files: { type: 'number' },
  open_batches: { type: 'number' }, open_numbers: { type: 'array', items: { type: 'number' } },
  windows: { type: 'number' }, recoveries: { type: 'number' }, open_work_count: { type: 'number' }, not_finished: { type: 'string' },
  note: NOTE, error: ERR },
  required: ['denied', 'exit_code', 'complete', 'wait', 'loop_step', 'builder_open', 'iteration', 'status', 'step', 'attempt', 'batch_files', 'open_batches', 'open_numbers', 'windows', 'recoveries', 'open_work_count', 'not_finished', 'note', 'error'] }
// d: kind ('build' or 'loop'), sel (selector kb:NAME or index:I), name (label), phase, log, maxCalls, readers, pdfPasses,
//    kb (build), rerun (build, optional), index and runName (loop), afterFirst (optional)
const runner = (d, n) => run(`${AUTH}
Role: runner of ${d.kind === 'build' ? 'kb/build.py' : 'kb/improve.py'}, call ${n} of at most ${d.maxCalls} (${d.name}). Repository ${R}. Install nothing, commit nothing. Delete no database and no original source file. Start no agent. Do not do the work of a step yourself. Do not split, count or change data yourself.
Run this one command one time, from ${R}, in one foreground Bash call with timeout 600000, and run no other command:
${d.kind === 'build'
    ? `uv run python -B ${TOOLS}/build_call.py ${TARGETS} ${d.kb} ${d.log}-call-${n}${d.rerun && n === 1 ? ' --rerun ' + d.rerun : ''}`
    : `uv run python -B ${TOOLS}/loop_call.py ${TARGETS} ${d.index} ${d.runName} ${d.log}-call-${n}${d.endWait ? ' --end-wait' : ''}`}
When the Bash call reaches its timeout, the harness moves the process to the background: wait for its exit notification before any other action. Never start the command a second time.
Return the values of the one JSON line that the command prints (a key that the line lacks: "" for a text, 0 for a number, false for complete), denied (true when the harness or its permission classifier denied the command; then exit_code is -1), note and error. Return no other text.`, { label: `runner-${d.name}-${n}`, phase: d.phase, model: STANDARD, schema: STATE_SCHEMA })

const UNIT_SCHEMA = { type: 'object', properties: { done: { type: 'number', description: 'count of units with an output file after your work' }, open_work: { type: 'number' }, note: NOTE, error: ERR }, required: ['done', 'open_work', 'note', 'error'] }
const info = (d, extra) => `uv run python -B ${TOOLS}/kb_info.py ${TARGETS} ${d.sel}${extra ? ' ' + extra : ''}`
const AGENT_END = `Use "uv run" from ${R}. Install nothing, commit nothing. Delete no database and no original source file; delete the temporary files of this step that no later step reads. Start no agent. Run no test. The step runs one time. Write no model name into a record of the database. Never read a path under ${R}/_local/held-out/. Licences: document only; take no decision from a licence. Nothing gets discarded because it is incomplete: write each incomplete record with the missing part marked, and each open item as open work.`
const stepAgent = (d, step) => run(`${AUTH}
You are the agent of the build step ${step} of one knowledge base (${R}/${SKILL}, section of the coordinator). Repository ${R}.
1. Run one time, from ${R}: ${info(d, '--next')}
   The output holds the values of the knowledge base, next.step, next.marker and next.inputs of the build state, and content_items. When next.step differs from ${step}, do no other work: return done 0, open_work 0 and error "build state waits at another step".
2. Read the prompt file next.inputs.prompt (relative to ${R}) completely and follow it. It is your whole task.
3. When content_items is not empty: these files hold the items of the input of the iteration inside its target. Work on these items first. Then record what the prompt file asks for the rest, as far as one run allows, and write each remaining item into the key open_work of the marker file.
${step === 'meanings' || step === 'facts' ? '4. The owner\'s authorization of this run covers web research for definitions and sources. Each source found goes through kb/acquire.py into the source list (' + SPEC + ', section "Web research").\n' : ''}${AGENT_END}
Return done (1 when the file of next.marker exists after your work, else 0), open_work (the count of entries of the key open_work of the marker file), error.`, { label: `step-${step}-${d.name}`, phase: d.phase, model: STANDARD, schema: UNIT_SCHEMA })
// Step maps of kb/build.py: the agent writes the map files of next.inputs.maps. The step has no marker file and no
// empty output: only a map file with kb:status proposed or reviewed ends it (kb/table_import.py map_blocks).
const mapsAgent = (d) => run(`${AUTH}
You are the agent of the build step maps of one knowledge base (${R}/${SKILL}, section of the coordinator). Repository ${R}.
1. Run one time, from ${R}: ${info(d, '--next')}
   The output holds next.step and next.inputs of the build state. When next.step differs from maps, do no other work: return done 0, open_work 0 and error "build state waits at another step".
2. Read the prompt file next.inputs.prompt (relative to ${R}) completely and follow it for each entry of next.inputs.maps. Write each map file at the path of its entry only.
${AGENT_END}
Return done (the count of entries of next.inputs.maps whose map file exists after your work with kb:status proposed or reviewed), open_work (the count of the other entries), error.`, { label: `step-maps-${d.name}`, phase: d.phase, model: STANDARD, schema: UNIT_SCHEMA })
const reader = (d, attempt, n) => () => run(`${AUTH}
You are a reader agent of the build step decision-review of one knowledge base (${R}/${SKILL}, section of the coordinator). Repository ${R}.
1. Run one time, from ${R}: ${info(d, `--batch ${attempt} ${n} --next`)}
   The output holds db, build_out, source_list, domain, batch_input, batch_output and next.inputs.prompt.
2. When the file batch_output exists: do no other work. Return done 1, open_work 0, error "".
3. Else read the prompt file next.inputs.prompt (relative to ${R}; skills/knowledge-curation/agents/decision-review.md when next holds no prompt) completely and follow it, with the exception below. Values of the coordinator: db, out (build_out), input (batch_input), output (batch_output), REVIEWER: improvement-loop-${TAGNAME}-batch-${n}, skill ${SKILL}, source_list, domain.
Exception: do not run command LOAD of the prompt file. Write no record into the database. Write only the file output. One loader of the workflow loads each output file, one file after the other. Commands READ and PASSAGE stay: they only read.
${AGENT_END} Each decision of the batch gets one review row or one open_work entry.
Return done (1 when the output file exists after your work, else 0), open_work (count of open_work entries), error.`, { label: `reader-${d.name}-${n}`, phase: d.phase, model: STANDARD, schema: UNIT_SCHEMA })
const pdfAgent = (d, step, i, k) => () => run(`${AUTH}
You are agent ${i + 1} of ${k} of the build step ${step} of one knowledge base (${R}/${SKILL}, section "Building an ontology", steps 3 and 4). Repository ${R}.
1. Run one time, from ${R}: ${info(d, '--next')}
   next.inputs holds ${step === 'pdf' ? 'windows' : 'recoveries'} (a list) and prompt. When next.step differs from ${step}, do no other work.
2. Your units are the entries of this list at the positions p (first position 0) with p modulo ${k} equal to ${i}. Take no other entry: another agent takes it.
3. Read the prompt file next.inputs.prompt (relative to ${R}) completely and follow it for each of your units, one after the other. Write the output file that the unit names.
${AGENT_END}
Return done (count of your units with an output file after your work), open_work (count of your units without output file), error.`, { label: `${step}-${d.name}-${i + 1}`, phase: d.phase, model: STANDARD, schema: UNIT_SCHEMA })
const builderAgent = (d, i, k, round) => () => run(`${RULES}
You are agent ${i + 1} of ${k} of step builder-change of one iteration of the improvement loop (round ${round} of at most ${LIMIT.builderRounds} of the step: writer, then reviewer, then fixer).
1. Run one time, from ${R}: ${info(d, '--tasks')}
   The key tasks holds the open agent tasks of the iteration, in file order. Your task is the task of step builder-change at position ${i} of the tasks of that step (first position 0). When no such task exists, do no other work: return changed false.
2. Do this task as ${SPEC} defines it (sections "Steps of an iteration", step builder-change, and "Changes to code, skills, scripts, instructions and commands"). The task names its role, its finding, its files and its output paths. apply_changes is false: the result is the proposal P-K.json with the patch P-K.patch in the folder proposals of the iteration. Change no tracked file of ${R}: make the change in a Git worktree that you create with git worktree add --detach LOOP_DIR/iteration-N/builder-change/worktree-K HEAD (this one git command is allowed), run the tests of the changed module there, and write the unified diff as the patch. A task file of kb/improve.py that names another method wins.
3. The proposal states in its key reason: the cause, and the scope of the change: "generic" (code, prompt or rule file for every knowledge base) or "kb" (a file under kb/NAME/). A rule for one domain goes into kb/NAME/, never into a generic script.
4. Write the result of your task where kb/improve.py reads it (the task names the file), so that the next call of kb/improve.py continues.
Return changed (true when you wrote or changed a proposal), not_done and error.`, { label: `builder-${d.name}-r${round}-${i + 1}`, phase: d.phase, model: STANDARD, schema: CHANGE_SCHEMA })
const LOAD_SCHEMA = { type: 'object', properties: {
  loaded: { type: 'number' }, failed: { type: 'number' }, absent: { type: 'number' },
  failed_batches: { type: 'array', items: { type: 'number' } }, note: NOTE, error: ERR },
  required: ['loaded', 'failed', 'absent', 'failed_batches', 'note', 'error'] }
const loader = (d, attempt, numbers) => fixed(`loader-${d.name}`, d.phase,
  `uv run python -B ${TOOLS}/load_batches.py ${TARGETS} ${d.sel} ${d.log}-load ${attempt} ${numbers.join(' ')}`, LOAD_SCHEMA,
  `The last output line has the form loaded=L failed=F absent=A failed_batches= N1 N2: return these values. Do not repair a failed load.`)
const loadFixer = (d, attempt, n) => run(`${AUTH}
Role: load corrector of one output file of build step decision-review (${d.name}, batch ${n}). Repository ${R}.
1. Run one time: ${info(d, `--batch ${attempt} ${n}`)}
2. Read ${R}/${d.log}-load/load-${attempt}-${n}.err. Correct the cause in the file batch_output only (a wrong key, a wrong value form): change no review decision and no reason text. Keep a copy of the file before your change beside it with the suffix .before-fix.
3. Run one time, from ${R}: uv run python -B kb/ontology.py --db DB load BATCH_OUTPUT (the values of step 1).
${AGENT_END}
Return done (1 when the load command ended with exit code 0, else 0), open_work 0, error.`, { label: `load-fixer-${d.name}-${n}`, phase: d.phase, model: STANDARD, schema: UNIT_SCHEMA })
const EMPTY_SCHEMA = { type: 'object', properties: { written: { type: 'number' }, step: { type: 'string' }, note: NOTE, error: ERR }, required: ['written', 'step', 'note', 'error'] }

const drive = async (d) => {
  const stepRuns = {}
  const calls = []
  let last = null, end = 'call limit', pdfPasses = 0, builderRounds = 0, agentsStarted = 0
  for (let n = 1; n <= d.maxCalls; n++) {
    const st = await runner(d, n)
    if (!st) { await fail(d.name, `Runner call ${n} returned no result`, `The script starts no second call with the same input. Logs: ${d.log}-call-${n}.out and .err.`); end = `runner call ${n} returned no result`; break }
    last = st
    calls.push({ n, exit: st.exit_code, status: st.status, step: st.step, wait: st.wait, loop_step: st.loop_step })
    log(`${d.name} call ${n}: exit ${st.exit_code}, ${d.kind === 'loop' ? `loop step ${st.loop_step || '-'}, wait ${st.wait}, ` : ''}build ${st.status} at ${st.step || '-'}, open batches ${st.open_batches}, windows ${st.windows}`)
    const exitOk = st.exit_code === 0 || (d.kind === 'loop' && st.exit_code === 3)
    if (st.denied || !exitOk) { await fail(d.name, st.denied ? `Harness denied the command of runner call ${n}` : `Command of runner call ${n} ended with exit code ${st.exit_code}`, `Logs: ${d.log}-call-${n}.out and .err. Error: ${String(st.error).slice(0, 600)}. A second call has the same input, so this unit ends here.`); end = `exit code ${st.exit_code}`; break }
    if (d.kind === 'loop' ? st.complete : st.status === 'complete') { end = 'complete'; break }
    if (n === 1 && d.afterFirst) await d.afterFirst(st)
    const wait = d.kind === 'build' ? (st.status === 'waiting' ? 'build' : 'unknown') : st.wait
    if (wait === 'builder') {
      builderRounds += 1
      if (builderRounds > LIMIT.builderRounds) { await fail(d.name, `Step builder-change waits after ${LIMIT.builderRounds} rounds`, 'The step has 1 work round, 1 review and 1 fix. The iteration ends here; its open tasks stay open findings.'); end = 'builder-change round limit'; break }
      const open = [...Array(Math.max(1, st.builder_open || 1)).keys()]
      const k = builderRounds === 1 ? (await take(d.name, open, LIMIT.builderTasks, 'open tasks of step builder-change (positions)', 'Their findings stay open.')).length
        : Math.min(open.length, LIMIT.builderTasks)
      const tasks = []
      for (let i = 0; i < k; i++) tasks.push(builderAgent(d, i, k, builderRounds))
      agentsStarted += k
      await parallel(tasks)
      continue
    }
    if (wait !== 'build' || !st.step) { await fail(d.name, `Runner call ${n} gives no step to work on (wait "${st.wait}", build status "${st.status}", step "${st.step}")`, `Logs: ${d.log}-call-${n}.out and .err. The module text of ${TOOLS}/loop_call.py defines its values. This unit ends here.`); end = `wait ${wait}`; break }
    const step = st.step
    if (step === 'pdf' || step === 'pdf-recovery') {
      pdfPasses += 1
      const units = step === 'pdf' ? st.windows : st.recoveries
      if (pdfPasses > d.pdfPasses || !units) { await fail(d.name, `Build waits at step ${step} after ${pdfPasses - 1} passes of the PDF agents (limit ${d.pdfPasses}), or the state lists no unit`, `Open units: ${units}. The build keeps its state: a later launch or a later iteration continues at this step with the same command.`); end = `waits at ${step}`; break }
      const k = Math.min(units, LIMIT.pdfAgents)
      const tasks = []
      for (let i = 0; i < k; i++) tasks.push(pdfAgent(d, step, i, k))
      agentsStarted += k
      const results = await parallel(tasks)
      if (results.filter(Boolean).length < k) await fail(d.name, `${k - results.filter(Boolean).length} agents of step ${step} returned no result`, 'Their units stay open for the next pass.')
      continue
    }
    if (step === 'maps') {
      stepRuns[step] = (stepRuns[step] || 0) + 1
      if (stepRuns[step] > 1) { await fail(d.name, 'Build waits at step maps a second time', 'A map waits for the user (kb:status reviewed) or breaks a rule of the map file (next.inputs.maps lists the status of each map). This unit ends here; the steps after it did not run.'); end = 'waits at maps a second time'; break }
      agentsStarted += 1
      const r = await mapsAgent(d)
      if (!r) await fail(d.name, 'Agent of step maps returned no result', 'No second agent runs for this step.')
      else if (r.open_work || r.error) await fail(d.name, 'Agent of step maps left maps open', `Maps written: ${r.done}. open_work: ${r.open_work}. Error: ${String(r.error || '(none)').slice(0, 1000)}`)
      continue
    }
    if (!WAIT_STEPS.includes(step)) { await fail(d.name, `Build waits at step ${step}, and the step list of this workflow does not hold it`, `Step list: pdf, pdf-recovery, maps, ${WAIT_STEPS.join(', ')}.`); end = `waits at ${step}`; break }
    stepRuns[step] = (stepRuns[step] || 0) + 1
    if (stepRuns[step] === 1) {
      if (step === 'decision-review') {
        const attempt = Number.isInteger(st.attempt) && st.attempt >= 1 ? st.attempt : 0
        let numbers = [...new Set((Array.isArray(st.open_numbers) ? st.open_numbers : []).filter(v => Number.isInteger(v) && v >= 1))].sort((a, b) => a - b)
        if (!attempt || !numbers.length) await fail(d.name, 'Runner returned no attempt number or no open batch number for step decision-review', `attempt ${st.attempt}, open batches ${st.open_batches}. The script starts no reader. Code writes the output files without records in the next call.`)
        numbers = await take(d.name, numbers, d.readers, 'open batches of step decision-review', 'Their decisions become open work in the build state.')
        if (attempt && numbers.length) {
          agentsStarted += numbers.length + 1
          const results = await parallel(numbers.map(n2 => reader(d, attempt, n2)))
          const missing = numbers.filter((n2, i) => !results[i] || !results[i].done)
          if (missing.length) await fail(d.name, `${missing.length} readers wrote no output file`, `Batches: ${missing.join(', ').slice(0, 1200)}. No second reader runs for these batches: their decisions become open work.`)
          const ld = await loader(d, attempt, numbers)
          if (!ld) await fail(d.name, 'Loader returned no result', `Log folder: ${d.log}-load/.`)
          else {
            const failedNumbers = [...new Set((Array.isArray(ld.failed_batches) ? ld.failed_batches : []).filter(v => numbers.includes(v)))].slice(0, LIMIT.loadFixers)
            if (ld.failed > failedNumbers.length) await fail(d.name, `${ld.failed - failedNumbers.length} failed loads above the limit of ${LIMIT.loadFixers} load correctors`, `Log folder: ${d.log}-load/. The review rows of these files are absent from the database; their decisions stay open work.`)
            for (const n2 of failedNumbers) {   // one database writer at a time
              agentsStarted += 1
              const fx = await loadFixer(d, attempt, n2)
              if (!fx || !fx.done) await fail(d.name, `Load of batch ${n2} failed, also after the one correction`, `Files: ${d.log}-load/load-${attempt}-${n2}.err. Error: ${fx ? String(fx.error).slice(0, 300) : 'no result'}`)
            }
          }
        }
      } else {
        agentsStarted += 1
        const r = await stepAgent(d, step)
        if (!r) await fail(d.name, `Agent of step ${step} returned no result`, 'No second agent runs for this step.')
        else if (!r.done || r.error) await fail(d.name, `Agent of step ${step} reported a failure`, `Marker written: ${r.done}. open_work: ${r.open_work}. Error: ${String(r.error || '(none)').slice(0, 1000)}`)
      }
    } else if (stepRuns[step] === 2) {
      const e = await fixed(`empty-outputs-${d.name}-${step}`, d.phase, `uv run python -B ${TOOLS}/empty_outputs.py ${TARGETS} ${d.sel}`, EMPTY_SCHEMA)
      if (!e || !e.written) await fail(d.name, `Build waits at step ${step} again, and code wrote no empty output file`, `Error: ${e ? String(e.error).slice(0, 400) : 'no result'}. The next call shows the state.`)
    } else { await fail(d.name, `Build waits at step ${step} a third time`, 'The script has no other input for this step. This unit ends here; the steps after it did not run.'); end = `waits at ${step} a third time`; break }
  }
  // An iteration whose build still waits: one last call ends the wait, so that steps measure-after, close and report
  // run on the current records. The open units stay open work for a later iteration.
  if (d.kind === 'loop' && end !== 'complete' && last && !last.denied) {
    const st = await runner({ ...d, endWait: true }, calls.length + 1)
    calls.push({ n: calls.length + 1, exit: st ? st.exit_code : null, end_wait: true })
    if (st && st.complete) end = `complete after the end of the wait (${end})`
    else await fail(d.name, 'The iteration did not reach its report after the end of the wait', `Logs: ${d.log}-call-${calls.length}.out and .err. State before: ${end}.`)
  }
  return { name: d.name, end, complete: end.startsWith('complete'), calls: calls.length, last_step: last ? (last.loop_step || last.step || '') : '', agents: agentsStarted }
}

// One iteration of the improvement loop on the target with the index i.
const PREP_SCHEMA = { type: 'object', properties: { ok: { type: 'boolean' }, new_sources: { type: 'number' }, target_kind: { type: 'string' }, held_out: { type: 'boolean' }, refused_text: { type: 'string', description: 'key refused_text; "" when the line holds none' }, note: NOTE, error: ERR }, required: ['ok', 'new_sources', 'target_kind', 'held_out', 'refused_text', 'note', 'error'] }
const iteration = async (i, runName, phaseName, variant, addSources) => {
  const name = `${runName}`
  const prep = await fixed(`iteration-file-${name}`, phaseName,
    `uv run python -B ${TOOLS}/iteration_file.py ${TARGETS} ${i} ${runName} --add-sources ${addSources ? LIMIT.addSources : 0} --pages ${addSources ? LIMIT.addPages : 0} --variant ${variant}`, PREP_SCHEMA,
    'Put the texts of the key refusals of the line into the field note.')
  if (prep && prep.refused_text) await fail(name, 'Staged sources not registered', prep.refused_text)
  if (!prep || !prep.ok) { await fail(name, 'Iteration file not written or refused', `Note: ${prep ? String(prep.note).slice(0, 800) : 'no result'}. The iteration does not start.`); return { name, end: 'no iteration file', complete: false, calls: 0, last_step: '', agents: 0 } }
  return drive({ kind: 'loop', sel: `index:${i}`, index: i, runName, name, phase: phaseName, log: `${LOGS}/${name}`, maxCalls: LIMIT.loopCalls, readers: LIMIT.readers, pdfPasses: LIMIT.pdfPassesIteration })
}

const reportAgent = (file, sections, data) => run(`${RULES}
Role: report of the launch ${TAGNAME}. Change no file except ${file} and ${T}/to-review.md.
First append to ${T}/to-review.md each entry of this list that has written false, one section each (command of the rules above): ${JSON.stringify(failures.map(f => ({ step: f.step, title: f.title, written: f.written })))}.
Then write ${file}. Read ${SPEC} (section "Workflow"), the files of this launch under ${T}/ (logs/${TAGNAME}/, rounds/round-${ROUND}/, to-review.md) and git log --oneline -40. When a file does not exist, state that.
Values of the script: ${JSON.stringify(data).slice(0, 12000)}.
Sections: ${sections}. Each part of the round gets its result: done with its commit and its check, or not done with the cause. Separate the failures of the process and the code from the open work of the content of a knowledge base. Name the agents and models that did the work (this file is untracked).
Return changed (true when the report file exists), not_done and error.`, { label: `report-${TAGNAME}`, phase: 'Report', model: STANDARD, schema: CHANGE_SCHEMA })

log(`Launch ${TAGNAME}. Maximum agent count of this launch: ${MAX_TOTAL} (${MAX[HARDEST]} ${HARDEST}, ${MAX[STANDARD]} ${STANDARD}, ${MAX[MECHANICAL]} ${MECHANICAL}, ${MAX[COMMIT]} ${COMMIT}). Rounds: each change item 1 work round, 1 review, 1 fix; tests 2 runs and 1 fix; kb/improve.py at most ${LIMIT.loopCalls} calls per iteration; each agent step 1 run; step pdf at most ${LIMIT.pdfPassesIteration} passes; step builder-change ${LIMIT.builderRounds} rounds; round stop at most ${LIMIT.roundTasks} changes and ${LIMIT.reverts + 1} generalization checks.`)

// =================================================================================================================
// Round: one iteration per target in the order of the round, then the stop: build, clear, fix.
// =================================================================================================================
// Order of the round r for n targets: a Latin square (Williams design) that code builds from the seed. Over n
// rounds each target takes each position 1 time. Code shuffles the targets and the rows with a linear congruential
// generator of the seed (the sandbox has no random source). For an odd n, the rounds n+1 to 2n use the mirror square.
// Each later block of rounds takes a new square from a new seed value.
const latinOrder = (n, r, seed) => {
  const block = Math.floor((r - 1) / n)
  const even = n % 2 === 0   // the mirror of a Williams square of an even n holds the same rows: an even n takes a new square
  let x = (seed + 7919 * (even ? block : Math.floor(block / 2))) % 2147483647
  if (x <= 0) x += 2147483646
  const next = () => { x = (x * 48271) % 2147483647; return x }
  const shuffle = (list) => { const a = list.slice(); for (let i = a.length - 1; i > 0; i--) { const j = next() % (i + 1); const t = a[i]; a[i] = a[j]; a[j] = t } return a }
  const first = [0]
  for (let k = 1; first.length < n; k++) { first.push(k); if (first.length < n) first.push(n - k) }
  const symbols = shuffle([...Array(n).keys()])
  const rows = shuffle([...Array(n).keys()])
  const row = rows[(r - 1) % n]
  const order = first.map(v => symbols[(v + row) % n])
  return !even && block % 2 === 1 ? order.reverse() : order
}

{
  phase('Schedule')
  const COUNT_SCHEMA = { type: 'object', properties: { ok: { type: 'boolean' }, kbs: { type: 'number' }, targets: { type: 'number' }, note: NOTE, error: ERR }, required: ['ok', 'kbs', 'targets', 'note', 'error'] }
  const count = await fixed('target-count', 'Schedule', `uv run python -B ${TOOLS}/targets.py check ${TARGETS}`, COUNT_SCHEMA, 'Put the texts of the key errors of the line into the field note.')
  const n = count && Number.isInteger(count.targets) ? Math.min(count.targets, LIMIT.maxTargets) : 0
  if (n < LIMIT.minTargets) {
    await fail('schedule', 'The target list holds fewer than 2 targets', `Result: ${count ? JSON.stringify(count).slice(0, 400) : 'none'}. The rule for a generic change needs 2 targets. The launch ends here.`)
    return { round: ROUND, stop: 'No round ran: fewer than 2 targets in the target list.', failures: failures.length }
  }
  if (count.targets > n) await fail('schedule', `${count.targets - n} of ${count.targets} targets above the limit ${n}`, `No iteration runs for the target indexes ${n} to ${count.targets - 1} in this round.`)
  if (count && !count.ok) await fail('schedule', 'targets.json holds errors', `Errors: ${String(count.note).slice(0, 800)}. An iteration of a target with an error can fail; the round goes on.`)
  const PROBE_SCHEMA = { type: 'object', properties: { ok: { type: 'boolean' }, kbs: { type: 'number' }, files: { type: 'number' }, coverage_text: { type: 'string', description: 'key coverage_text' }, note: NOTE, error: ERR }, required: ['ok', 'kbs', 'files', 'coverage_text', 'note', 'error'] }
  const probes = await fixed('probe-sets', 'Schedule', `uv run python -B ${TOOLS}/probe_sets.py ${TARGETS}`, PROBE_SCHEMA)
  if (!probes || !probes.ok) await fail('schedule', 'Probe sets not written', `The generalization check of the round stop reads ${TREL}/probe/*.json. Result: ${probes ? JSON.stringify(probes).slice(0, 400) : 'none'}.`)
  const order = latinOrder(n, ROUND, SEED)
  log(`round ${ROUND}: ${n} targets, seed ${SEED}, order of the target indexes ${order.join(' ')}. No agent brief names this order.`)
  const tag = await gitOne(`round-tag-${ROUND}`, `git tag round-start/improvement-loop-${ROUND}-L${LAUNCH}`, 'Schedule')
  if (!tag || !tag.committed) await fail('schedule', 'Git created no tag of the round start', `Tag round-start/improvement-loop-${ROUND}-L${LAUNCH}. The generalization check needs this tag for the state before the changes.`)

  phase('Iterations')
  const iterations = []
  for (let p = 0; p < order.length; p++) {   // one after another: one Git work tree, one test suite, one database writer
    const i = order[p]
    const it = await iteration(i, `round-${ROUND}-L${LAUNCH}-target-${i}`, 'Iterations', ((ROUND - 1) % 3) + 1, true)
    iterations.push({ position: p + 1, target: i, ...it })
    log(`round ${ROUND}, position ${p + 1} of ${n}: ${it.end}, ${it.calls} calls, ${it.agents} agents`)
  }

  phase('Round stop')
  const COLLECT_SCHEMA = { type: 'object', properties: { proposals: { type: 'number' }, open_proposals: { type: 'number' }, builder_findings: { type: 'number' }, reopened: { type: 'number' }, same_check: { type: 'number' }, reports: { type: 'number' }, note: NOTE, error: ERR }, required: ['proposals', 'open_proposals', 'builder_findings', 'reopened', 'same_check', 'reports', 'note', 'error'] }
  const collect = await fixed('round-collect', 'Round stop', `uv run python -B ${TOOLS}/round_collect.py ${TARGETS} ${ROUND}`, COLLECT_SCHEMA)
  const ROUND_DIR = `${T}/rounds/round-${ROUND}`
  const DECISION_SCHEMA = { type: 'object', properties: {
    tasks: { type: 'array', items: { type: 'object', properties: {
      id: { type: 'string' }, kind: { type: 'string', enum: ['apply-proposal', 'change', 'revert'] }, scope: { type: 'string', enum: ['generic', 'kb', 'loop'] },
      title: { type: 'string' }, proposal: { type: 'string', description: 'kind apply-proposal: the path of the proposal JSON file relative to the repository root; else ""' },
      commit: { type: 'string', description: 'kind revert: the hash of the commit to revert; else ""' },
      task: { type: 'string', description: 'kind change: the complete brief of the writer; else ""' } }, required: ['id', 'kind', 'scope', 'title', 'proposal', 'commit', 'task'] } },
    held: { type: 'number', description: 'count of proposals that stay proposals' }, note: NOTE, error: ERR }, required: ['tasks', 'held', 'note', 'error'] }
  const decision = await run(`${RULES}
Role: manager of the stop at the end of round ${ROUND}. Hardest-task class: you decide. Change no tracked file. Write ${ROUND_DIR}/decision.md.
Read ${ROUND_DIR}/collect.json (proposals, builder findings, reopened findings, check names with findings in 2 or more targets, the report.md and to-review.md of each iteration), the reports and proposal files that it names, ${T}/to-review.md (the entries of this launch ${TAGNAME}) and the decision files of the earlier rounds (${T}/rounds/). Values of the script: ${JSON.stringify(iterations).slice(0, 3000)}.
Decide at most ${LIMIT.roundTasks} tasks, the tasks with the largest effect on the measures first:
1. kind apply-proposal, scope generic: a proposal that changes generic code, a prompt file or a generic rule file, only when findings with the same cause exist in at least 2 targets (this round or an earlier round; state the 2 findings in the decision file). A proposal with evidence from 1 target stays a proposal: count it in held and record it for the later rounds.
2. kind apply-proposal, scope kb: a proposal that changes only files under kb/NAME/ of the knowledge base of its finding.
3. kind change, scope loop: a defect of the loop itself that this round shows (kb/improve.py, the tools under ${TOOLS}/, the workflow briefs, an instruction, a command): the loop improves itself. The task holds the file, the behavior, the test and the check.
4. kind revert: a commit of the stop of an earlier round, when a finding that this commit closed has the status reopened in this round, or when a measure of another target moved in its bad direction after it.
A rule for one domain never goes into a generic script. Lean and each other validation language are out of scope. Take no decision from a licence.
Return tasks, held and error.`, { label: `manager-round-${ROUND}`, phase: 'Round stop', model: HARDEST, schema: DECISION_SCHEMA })
  const listed = decision && Array.isArray(decision.tasks) ? decision.tasks : []
  await take('round stop', listed.map(t => t.title), LIMIT.roundTasks, 'tasks of the manager', `The decision file ${ROUND_DIR}/decision.md holds them.`)
  const tasks = listed.slice(0, LIMIT.roundTasks)
  if (!decision) await fail('round stop', 'Manager returned no result', 'No proposal and no change gets applied in this round. The proposals stay in the loop folders.')
  const APPLY_SCHEMA = { type: 'object', properties: { applied: { type: 'boolean' }, exit_code: { type: 'number' }, hash: { type: 'string' }, note: NOTE, error: ERR }, required: ['applied', 'exit_code', 'hash', 'note', 'error'] }
  const applied = []
  for (let k = 0; k < tasks.length; k++) {   // one after another
    const t = tasks[k]
    if (t.kind === 'apply-proposal' && /^(tmp|_local)\/[\w./-]+\.json$/.test(t.proposal)) {
      const r = await serial(() => fixed(`apply-${k + 1}`, 'Round stop', `uv run python -B ${TOOLS}/apply_proposal.py ${t.proposal} ${LOGS}/apply-${k + 1} --targets ${TARGETS}`, APPLY_SCHEMA))
      if (!r || !r.applied) await fail('round stop', `Proposal not applied: ${t.title}`, `File ${t.proposal}. Logs ${LOGS}/apply-${k + 1}.out and .err. The command applies nothing when the patch check or a test fails; the proposal stays.`)
      applied.push({ id: t.id, kind: t.kind, scope: t.scope, title: t.title, hash: r && r.applied ? r.hash : '' })
    } else if (t.kind === 'change' && t.scope !== 'loop') {
      // A task of the kind change repairs the loop. A generic change needs findings in 2 targets and the comparison.
      const cause = `kind change with the scope ${t.scope}. A change outside the loop needs a proposal for kb/improve.py apply: the proposal holds its findings, and the generalization check compares it.`
      await fail('round stop', `Task held: ${t.title}`, `Cause: ${cause} Task: ${t.task}`)
      applied.push({ id: t.id, kind: t.kind, scope: t.scope, title: t.title, hash: '', status: 'held', cause })
    } else if (t.kind === 'change' && t.task) {
      const r = await change({ id: `r${ROUND}-${t.id}`, title: t.title, phase: 'Round stop', ids: `${IDS}/stop`, paths: 'each tracked file of code, tests, skills and instructions, except .gitignore, AGENTS.md, CLAUDE.md and the database files', spec: SPEC_ALL, subject: `fix(kb): round ${ROUND}, ${String(t.title).slice(0, 80)}`, task: `Source: ${ROUND_DIR}/decision.md.\nTask: ${t.task}` })
      applied.push({ id: t.id, kind: t.kind, scope: t.scope, title: t.title, hash: r.commit })
    } else if (t.kind === 'revert' && /^[0-9a-f]{7,40}$/.test(t.commit)) {
      const r = await gitOne(`revert-${k + 1}`, `git revert --no-edit ${t.commit}`, 'Round stop')
      if (!r || !r.committed) await fail('round stop', `Revert failed: ${t.title}`, `Commit ${t.commit}. Error: ${r ? String(r.error).slice(0, 300) : 'no result'}`)
      applied.push({ id: t.id, kind: t.kind, scope: t.scope, title: t.title, hash: r && r.committed ? r.hash : '' })
    } else await fail('round stop', `Task of the manager without a valid value: ${t.title}`, `kind ${t.kind}, proposal "${t.proposal}", commit "${t.commit}".`)
  }
  const tests = applied.some(a => a.kind === 'change' && a.hash) ? await testCycle('stop', `${IDS}/stop`, 'Round stop') : null

  // Generalization check: 1 time per round on the generic changes; on a failed check 1 revert, newest first, then
  // the check again with one change fewer (another input), at most LIMIT.reverts times; then the rest in one step.
  const generic = applied.filter(a => a.scope === 'generic' && a.kind === 'apply-proposal' && a.hash)
  const GEN_SCHEMA = { type: 'object', properties: { ran: { type: 'boolean', description: 'true when the 2 result folders before and after exist' }, note: NOTE, error: ERR }, required: ['ran', 'note', 'error'] }
  const COMPARE_SCHEMA = { type: 'object', properties: { passed: { type: ['boolean', 'null'] }, worse: { type: 'array', items: { type: 'string' } }, unavailable: { type: 'array', items: { type: 'string' } }, note: NOTE, error: ERR }, required: ['passed', 'worse', 'unavailable', 'note', 'error'] }
  const coverage = (probes && probes.coverage_text) || 'coverage of the source types not recorded'
  const generalization = []
  let live = generic.slice()
  for (let g = 0; g <= LIMIT.reverts && live.length; g++) {
    const before = `${ROUND_DIR}/generalization/check-1/before`
    const after = `${ROUND_DIR}/generalization/check-${g + 1}/after`
    const build = await run(`${RULES}
Role: builds of the generalization check ${g + 1} of at most ${LIMIT.reverts + 1} of round ${ROUND} (${SPEC}, section "Benchmark knowledge base"; ${R}/${SKILL}, section "Measuring a built knowledge base with the benchmark"). Change no tracked file. Work folder: ${ROUND_DIR}/generalization/check-${g + 1}/.
Probe set: the source files of the key targets of each file ${T}/probe/*.json. State before the changes: the tag round-start/improvement-loop-${ROUND}-L${LAUNCH}; create one Git worktree of this tag under the work folder with git worktree add --detach (this one git command is allowed)${g ? ' or use the folder before of check 1 when it exists' : ''}. State after the changes: the work tree of ${R}.
BEFORE is ${before} and AFTER is ${after}, both under ${R}. Run uv run python -B kb/benchmark.py run --targets FILE... --out BEFORE --db BEFORE/kb.sqlite3 in the worktree of the tag${g ? ' (not again when BEFORE exists)' : ''}, and the same command with AFTER in ${R}. Run no comparison: the workflow runs it. Do the agent work of the benchmark build yourself by the prompt file skills/knowledge-curation/agents/benchmark-builder.md; start no agent.
Write ${ROUND_DIR}/generalization/check-${g + 1}/result.md: each measure before and after.
Return ran (true when both result folders hold a result.json) and error.`, { label: `generalization-${g + 1}`, phase: 'Round stop', model: STANDARD, schema: GEN_SCHEMA })
    // Code decides the result: kb/benchmark.py compare. passed null states that the comparison has no result.
    const check = build && build.ran ? await fixed(`generalization-compare-${g + 1}`, 'Round stop', `uv run python -B kb/benchmark.py compare ${before} ${after}`, COMPARE_SCHEMA,
      'The command prints one JSON object over several lines. Return its keys passed (true, false or null), worse and unavailable. The exit codes 1 and 3 are results of the comparison, not errors.') : null
    const ran = !!check && typeof check.passed === 'boolean'
    generalization.push({ check: g + 1, changes: live.length, ran, passed: ran && check.passed, worse: check ? check.worse : [], unavailable: check ? check.unavailable : [], coverage })
    if (!ran) { await fail('round stop', `Generalization check ${g + 1} gave no result`, `Measures without a value: ${check && check.unavailable.length ? check.unavailable.join(', ') : 'not recorded'}. Error: ${String((check || build || {}).error || '(none)').slice(0, 1000)}. Folder ${ROUND_DIR}/generalization/check-${g + 1}/. The ${live.length} generic changes of the round stay applied without this check. The round report lists this point.`); break }
    if (check.passed) break
    const victims = g < LIMIT.reverts ? [live[live.length - 1]] : live.slice().reverse()
    for (const v of victims) {
      const r = await gitOne(`revert-generic-${safe(v.id)}`, `git revert --no-edit ${v.hash}`, 'Round stop')
      if (!r || !r.committed) await fail('round stop', `Revert of a generic change failed: ${v.title}`, `Commit ${v.hash}.`)
      v.reverted = true
    }
    live = live.filter(v => !v.reverted)
    if (g === LIMIT.reverts) await fail('round stop', 'Generalization check failed also after the single reverts', `Code reverted each generic change of round ${ROUND}. Each one stays a proposal in its loop folder.`)
  }

  const CLEAN_SCHEMA = { type: 'object', properties: { removed: { type: 'array', items: { type: 'string' } }, bytes: { type: 'number' }, note: NOTE, error: ERR }, required: ['removed', 'bytes', 'note', 'error'] }
  const cleaned = await fixed('clean-rounds', 'Round stop', `uv run python -B ${TOOLS}/clean_rounds.py ${ROUND} --keep ${LIMIT.keepRounds}`, CLEAN_SCHEMA)
  if (!cleaned) await fail('round stop', 'Cleanup of the logs of old rounds returned no result', `Folders ${TREL}/logs/ and ${TREL}/test-ids/.`)

  phase('Report')
  const data = { round: ROUND, seed: SEED, order, iterations, collect, decision_tasks: tasks.map(t => ({ id: t.id, kind: t.kind, scope: t.scope, title: t.title })), held: decision ? decision.held : null, applied, tests, generalization, started }
  await reportAgent(`${ROUND_DIR}/report-L${LAUNCH}.md`, '"Order of the round (seed, order)", "Iterations" (each target: measures before and after, findings opened, closed and reopened, open work), "Changes and proposals" (applied, held, reverted, with the 2 targets of each generic change), "Generalization check (each result with its coverage: the source types with a probe and the source types without a probe)", "Tests", "Failures", "Stop for the coordinator"', data)
  return { round: ROUND, order, iterations: iterations.map(it => `target ${it.target}: ${it.end}`), applied: applied.length, held: decision ? decision.held : null, generalization,
    stop: `Round ${ROUND} ended. Read ${TREL}/rounds/round-${ROUND}/report-L${LAUNCH}.md. Next launch: args {round: ${ROUND + 1}}.`, failures: failures.length, started }
}

