# OfficeMind v19 change report

This report states what is done, what was tested, and what is not done.

## Done in this build

The newest work is sections 32, then 31, then 30, then 29, then 28, then 24, then 23,
then 22, then 21, then 20, then 19, then 18, then 17, then 16, then 15, then 14,
then 11 to 13, then 0.

### 32. Safe answers: who may answer, when, and only once

This section fixes the must-fix findings of the approvals review.

- **A link scanner cannot decide.** `AnswerServer` shows the request and one
  confirm button when a link is opened (`GET`). Only a press of that button
  (`POST`) writes the answer. `check_link()` reads a link and changes nothing.
- **The signed address decides who answers.** `ApprovalStore.decide()` matches
  the signed email first, so an empty employee id never matches a blank step. An
  address that is not on the request is refused. The link, the email reply and
  the online vote no longer use `any_pending`.
- **Modes are enforced.** In order mode only the first waiting approver may
  answer, and `_notify_approval` emails only that person. `notify_next_approver()`
  in `AutoRunner` emails the next person once, after the person before answers.
  The mode now goes to the web API, so "Any one approver" closes on the first
  answer and on a rejection.
- **A workflow resumes once.** `resume_decided()` writes `resumed = "claiming"`
  under the record lock before the run. A later tick or a button press cannot
  take the same record. A failed run is marked `failed` with `resume_error`.
  An `expired` request is marked `expired` and is not continued.
- **Writes cannot be lost.** `RecordStore` has one lock per record
  (`RecordStore.lock()`), shared by the window, the scheduler and the answer
  page. `decide`, `expire_due` and `pull_decisions` read and write under it.
- **A waiting push cannot erase an answer.** `approval_table.push()` leaves the
  answer columns alone when the record is still pending. `pull_decisions()` reads
  only decided rows (`fetch_decisions`) and follows the mode when it applies an
  answer.
- **Web API.** `POST /api/approvals` replaces the token of an existing approver
  (unique `(approval_id, email)`), `PATCH /api/approvals` writes the status into
  the admin table, and the vote update is guarded by `decision IS NULL`.
- **A sync failure reaches the page.** `approval_sync.sync()` returns warnings
  instead of hiding them.
- **Tests:** `tests/services/test_approval_rules.py` (10) and
  `tests/services/test_approval_runner.py` (4).

Still open from the review: signed codes in email replies, retry for `close()`,
link expiry, reminders, audit trail, delegation and retention.

### 31. Assistant skills, online approvals on Vercel and the local approvals log

- **The AI Assistant has a Skills list.** `app/services/skills.py` holds 28 ready
  prompts in five groups (Write, Communicate, Analyse, Plan, Automate). The left
  panel of `app/ui/pages/assistant.py` shows a search box and the list, with a
  heading for each group. A click puts the prompt in the composer and names the
  skill in the chat badge. The chat itself keeps its normal look: bubbles, the
  activity card, the tool switch line, and saved chats.
- **The online approvals database is the Next.js project in `web/`.** The
  FastAPI stand-in is removed, and `requirements.txt` no longer lists `fastapi`,
  `uvicorn` or `httpx`. The web API has `/api/health`, `/api/approvals`
  (register, votes, close) and `/api/tables` with
  `/api/tables/{name}/rows`. A vote on the `/a/{token}` page writes the answer
  into the admin table.
- **The admin defines the online table.** `app/services/approval_schema.py`
  keeps the name, the key column and the typed columns in
  `settings/approval_schema.json`, and pushes them with
  `POST /api/tables`. The web app makes the table with `web/lib/tables.ts`. After
  that the app only calls `GET /api/tables/{name}` to check the table; it does
  not change the online schema.
- **Approvals go online and come back offline.**
  `app/services/approval_sync.py` writes the waiting approvals into the online
  table (`push_record`, `push_pending`), reads the online rows (`pull_rows`), and
  keeps a local SQLite log (`ApprovalLog`, `settings/approvals_offline.sqlite`).
  The rows keep the shape of the shared approvals table, so one row moves between
  the online table, the local log and the workflow database without a change.
- **The Approvals page has the controls.** An **Online database** card has fields
  for the table name and the columns, and three buttons: **Push table**, **Check
  online** and **Sync online**. All work runs in a background thread.
- **Docs.** `docs/approvals-online.md` and `docs/assistant-skills.md` are new.

### 30. Workers, app tools for the AI, and the Activepieces placement

- **Workers are visible and a run has a time limit.** Each worker now registers in the
  queue database and sends a heartbeat every 5 seconds. `AutomationService.status()`
  returns `workers_detail` and `workers_online`, so a server screen can show each
  worker, its online state and its running job count. A clean stop marks the worker
  offline. A run that passes its limit stops with the status `timeout` (300 seconds by
  default, `timeout=` on `ExecutionManager`) instead of running forever. The
  **Executions** page now has a **Workers** card: one line per worker with its online
  mark, its running jobs and its last beat. The card hides when no worker has run.
  The page also stopped creating two layouts on one widget, and its detail panel moves
  below the table in a narrow window. The old `logs.detail` sidebar test was updated to
  the current page (`detail_panel`, `body_layout`).
- **The AI chat can use the connected apps.** `Toolbox.app_choices()` lists every saved
  connection and its actions, and `Toolbox.run_app()` calls one through the same
  checked executor a workflow step uses. `ToolChat` offers the `app` tool only while a
  connection exists, and the prompt names the connections. This is the Activepieces
  agent-tool idea in Python.
- **The sidebar and the settings page follow Activepieces.** Workspace items come
  first, then Automation (Executions, Action Centre), Connect and AI Studio, with
  Settings pinned at the bottom. Settings starts with the workspace group, then the
  person's preferences.

### 29. The email buttons write to the database. No reply is needed

- **The buttons open a page, not a mail reply.** Each approval email now has **Approve** and
  **Reject** buttons that open the approval node's new **Answer link**
  (`answer_url`, default `http://127.0.0.1:8765`). The page writes the answer to the shared
  approvals table at once, so the person does not reply to the email.
- **A signed link, so nobody else can answer.** `app/services/approval_links.py` signs the
  request id, the decision and the approver address with a secret kept in the project
  (`settings/approval_links.json`). A made-up or changed link shows "This link is not valid"
  and changes nothing.
- **The app serves the page while it is open.** `Scheduler` starts
  `approval_links.AnswerServer` on the port of the answer link, and stops it with the app. It
  listens on all network interfaces, so the answer link can use a phone-reachable address such
  as `http://192.168.1.20:8765`. The app must stay open for a click to work.
- **The workflow goes on at once.** After a saved click the scheduler reads the table and
  calls `AutoRunner.notify_decisions()` and `resume_decided()`, so the next step (for example
  the email to the Director) goes out without waiting for the 20-second check. The same read
  still happens on every tick, so a decision made in the database also moves the workflow.
- **The approval node has the field.** The panel has **Answer link** with a short note about
  the address and the phone case. An address that does not start with `http://` or `https://`
  is reported. A project that already has approval emails keeps them working.
- **Checks run:** `compileall` ok; `tests/services` 131 pass (3 new: a click writes the
  approved row and the next email goes out, a made-up link changes nothing, the email buttons
  open a web page), `tests/workflows` 44 pass, UI tests `agents_dialogs`, `builder_tabs`,
  `sidebar`, `branding_settings` 29 pass. I also started the real `AnswerServer` on a free
  port, opened the approve link with `urllib`, and saw HTTP 200, the callback run, and the row
  `approved` by `mary@acme.test` in SQLite. A real phone, a real mailbox and a live online
  database were **not** tried here.

### 28. The run reads the Database node, and an email answer goes to the table

- **The run reads the Database node first.** Before the first step of a live run,
  `Executor._prepare_database()` looks for the `db_data` node with
  **Write the approval requests and decisions to this database** ticked. It reads the type
  and the pasted address, connects, and makes the approvals table when it is missing. The
  note says which database and table are ready.
- **Every AI step sees the database.** The step context now holds `database` (engine,
  connection without the password, table, ready, note). A live AI Agent step gets that line
  at the start of its instruction, so it works in the right table. A test run changes
  nothing and only reads the details.
- **An answer to the approval email is written to the table.** The Approve or Reject button
  replies `APPROVE <id>` / `REJECT <id>` to the agent mailbox. When the clock reads that
  reply, `ApprovalStore.decide()` saves the request as approved or rejected and writes the
  row again, so the table shows the decision. The note names the table it wrote.
- **The AI reads the answer and the run goes on.** `AutoRunner.resume_decided()` starts the
  rest of the flow from the approval node, with the decided request in the context. A live
  AI step reads "The approval <id> is approved by <person>. Continue the work." and the
  resumed time is written to the table too.
- **Checks run:** `compileall` ok; `tests/services` 128 pass (3 new: a live run makes the
  table and tells each step, an AI step reads the database details, and an email reply
  writes the approved row). A live PostgreSQL or MySQL server, a real mailbox and a real AI
  provider were **not** tried here; the user must test those on their own PC.

### 24. The approval email goes out, and a failed send says why

- **"In app" now also emails.** The approval step in the reported workflow used **Notify
  through → In app**, so no email was sent and the run stayed waiting with no note. When
  **In app** is chosen and the mailbox from Settings → Channels can send, the request is also
  emailed. The step note reads "Also emailed 1 approver(s): …". **Email** and a messaging
  channel work as before.
- **Every mail step uses the Settings → Channels mailbox.** Send email, Read mailbox and the
  approval email take SMTP and IMAP from the project settings and the saved project secrets;
  a node keeps no password of its own. The approval panel says this under **Notify through**.
- **A send failure is shown, not hidden.** A refused login, a wrong server or a blocked
  connection now appears on the step note ("The approval email did not go out. … SMTP: …")
  and the approval still waits, so the reason is visible in the run log.
- **A reply is matched by the sender's address.** Each approval step now stores the approver's
  email. An `APPROVE <id>` reply decides the request when the sender's address matches, even
  when the stored employee id comes from an older request.
- **A long AI step still gives an answer.** An automatic AI step may make 12 tool calls (it
  was 6), and its last turn tells the AI to stop and answer, so the note no longer ends with
  "I used the tools, but I did not finish the answer".
- **Checks run:** `tests/services` 105 pass (2 new: In app also emails; a failed send is
  reported on the step) and `tests/agents` 53 pass. A live Gmail mailbox, WhatsApp and a real
  AI provider were **not** tried here; the user must test those on their own PC.

### 23. Approval emails that arrive, have buttons, and continue the run

- **The clock stops crashing on approvals.** `approvals.expire_due()` compared a stored `due`
  time with a time zone (`datetime.now(timezone.utc)`) with the local clock without one, so
  every tick logged `Approvals: can't compare offset-naive and offset-aware datetimes`.
  `_aware()` and `_pair()` now put both times in the same form. A damaged time is skipped
  instead of stopping the clock.
- **The real staff email is used.** The approval request took the approver from the sample
  list. `Executor._owner_person()` reads the project's staff list first (agent → employee),
  and `ApprovalStore.create(owner_lookup=...)` stores that employee, so the mail goes to the
  real address and the reply is accepted from that person. A reply also matches an older
  request by the employee name. The step note lists the addresses that were emailed.
- **The email has Approve and Reject buttons.** The HTML part of the approval mail has two
  `mailto:` buttons that answer the agent's own mailbox with `APPROVE <id>` or `REJECT <id>`.
  The plain text reply still works. `channels.send_email_smtp()` takes an optional `html`
  part; tests that pass their own sender are unchanged.
- **The workflow continues after the decision.** `AutoRunner.resume_decided()` finds every
  decided approval that is not yet followed up, and runs the rest of its flow from the
  approval node's true (approved) or false (rejected) branch. `Executor.run(start=...,
  start_port=...)` starts at that node and keeps the files the earlier part made, so the
  director's email still has the document. The follow-up is saved as a run with mode
  `approval` and the approval is marked `resumed`, so it happens once, even after a restart.
- **A workflow step asks no questions.** `ToolChat(..., autonomous=True)` adds a rule that the
  person is not present, so the agent does the work and reports it instead of asking "What
  would you like me to do with the files in this documents folder?". The scheduler and the
  builder run use it; the AI Assistant chat stays conversational.
- **Checks run:** `tests/services` 103 pass (4 new: aware-time tick, email buttons, a reply
  that continues to the Director, and the real staff address), `tests/workflows` 44 pass,
  `tests.ui.test_builder_tabs` and `tests.ui.test_sidebar` 20 pass. A live Windows mailbox,
  real WhatsApp and a real AI provider were **not** tried here.

### 22. Real runs at the time set: documents, attachments and approval replies

- **A clock runs scheduled workflows.** `app/services/run_schedule.py` decides when a schedule
  node is due: Every N minutes, Every N hours, Daily, Weekly, Monthly and five-part cron, with
  the start and end dates. `app/services/auto_runner.py` starts each due workflow once per
  minute in a live run. The minute that ran is kept in `settings/auto_runs.json`, so a restart
  does not repeat it. `app/ui/scheduler.py` ticks every 30 seconds off the UI thread, and
  `MainWindow` shows what ran in the run log.
- **The time is picked with a clock.** `TimesEditor` in `app/ui/node_panel.py` replaces the typed
  list with `QTimeEdit` rows and an Add time button. Existing flows keep working: the stored
  shape is still `["08:00"]`.
- **Documents live in the job folder of the agent's employee.** `node_config.role_folder()`
  turns the position into a folder name (`Secretary` → `secretary_agent_documents`). A document
  node with a bare file name saves there; a path with a folder keeps its own folder. The AI
  tools (`ai_tools.Toolbox(workspace, role=...)`) use the same folder when an agent step makes
  a document.
- **The email step attaches the created document.** `Executor` collects every file the run
  made. `Send email` and the project mail node attach them (new setting `attach_created`, on by
  default). A bare name in `attachments` is looked up in the job folder. The run record and the
  step note say how many files went.
- **Approvals can be answered from mail or WhatsApp.** An approval node with `notify_via` set
  to Email sends the request, the message and the created document to the approver's employee.
  A messaging channel sends the same words to the phone. `AutoRunner.check_approval_replies()`
  reads the inbox and applies `APPROVE ap_xxx` / `REJECT ap_xxx` from the employee's address.
- **The AI planner knows the new behaviour.** Rules 22 to 24 and the node help in
  `workflow_ai.py` say that a scheduled run is live, that files go in the job folder, that
  email attaches them, and that `notify_via` chooses the approval channel.
- **Checks run:** `tests/services` 99 pass (10 new in `test_schedule_and_auto.py`),
  `tests/workflows` 44 pass, `tests.ui.test_builder_tabs` and `tests.ui.test_sidebar` 20 pass.
  A live Windows mailbox, real WhatsApp and a real AI provider were **not** tried here.

### 21. The workflow is built, not promised

- **A workflow request always builds the file.** `looks_like_workflow()` in
  `app/services/workflow_ai.py` no longer lets one word block the build. Before, any sentence
  with "document" or "report" went to normal chat, so "create a secretary workflow that
  prepares documents" only got the words "I will build it". Now only a document the person asks
  to be made (`write a report`, `create a PDF`) is a document job. Words that name a step inside
  the workflow (`prepare documents`, `read email`) no longer stop it.
- **A prose answer is asked again.** When the AI answers with a promise instead of the plan,
  `WorkflowAssistant.send()` asks once more with `FORMAT_AGAIN` for the JSON plan. The chat
  shows "Asked the AI again for the workflow steps." and the app saves the `.flow` file.
- **The build no longer reads the `templates` folder.** `WorkflowAssistant` has no document
  reader, and `system_prompt()` has no template block. The plan follows the person's words and
  the app's knowledge. A file is used only when the person attaches it in the chat. The
  **Document templates** line above the message box is removed.
- **The assistant never promises.** The `ToolChat` system text says that the app builds the
  `.flow` file in Workflows and opens it on the canvas, and that it must never say it will build
  it later.
- **Tests fixed.** `tests/ui/test_assistant_workflow.py` called `replies.pop(0)` on a tuple and
  did not connect the live trace; both are fixed. New checks cover the secretary sentence with
  "prepare documents", a prose answer that is asked again, and the removed template read.

### 20. Mail: one node of each kind, a staff address list, and mail that starts the right work

- **The AI builder never makes two mail nodes.** `plan_to_flow()` in
  `app/services/workflow_ai.py` keeps one send step and one read step (and one send/read for a
  project mail node). A second one is dropped, and its links jump to the next step. Rule 9 of the
  system prompt says the same. The edges are de-duplicated after the jump.
- **The To field is a list of the employee emails.** `_email_choice()` in
  `app/ui/node_panel.py` shows every employee as "Name — position, department — email", read
  from the open project (`NodePanel._people()`). The first choice is **Automatic: the agent's
  employee**. The field stays editable, so `{{mail.0.from}}` still works. Used by Send email and
  by the project mailbox node.
- **An empty To is valid.** `node_config.problems()` no longer asks for a recipient, and
  `Executor._do_email()` writes to the employee the agent works for (`_owner_email()`, from the
  project's `agents.db`, then the in-app list).
- **Incoming mail acts only on a known employee with an agent.** `Engine.handle_inbound()` looks
  the sender address up in the staff list, then needs an enabled agent. A stranger, or an
  employee with no agent, gets no reply: only an audit line (`unknown_sender`,
  `no_agent_for_sender`).
- **The responsible workflow runs.** `Engine._responsible_workflow()` takes the intent workflow,
  then a workflow whose keywords or name appear in the subject and the body. When none matches,
  the message is only audited (`no_workflow`). A custom workflow can also be claimed by its
  subject alone. The engine then starts that workflow with its agent.
- Tests: `tests/agents/test_engine.py` (no reply for a stranger, no reply for an employee with no
  agent, disabled workflow does nothing, subject/keyword routing) and
  `tests/services/test_mail_nodes.py` (one mail node of each kind, automatic recipient).

### 19. The AI knows the whole system, knows office steps, and starts the workflow with the agent

- **New built-in node "Step"** (`task` in `app/data/integrations.py`, `app/services/node_config.py`,
  `app/ui/node_panel.py`). It is one office step in plain words, with no system behind it:
  "Check the calendar", "Print the minutes", "File the receipts". The settings are the instruction
  and an optional result name. The executor records the step for the agent (`_do_task()`), so a
  workflow no longer needs an integration for every step.
- **The AI now gets system knowledge, not only a node list.** `SYSTEM_KNOWLEDGE` in
  `app/services/workflow_ai.py` tells it what OfficeMind is, that each agent has one owner
  employee, that one employee may have many workflows, that one workflow is one kind of work,
  and exactly how a person builds a flow on the canvas (drag a node, click it, fill the right
  panel, drag from the dot to the next node, Save, Test). It also says that endpoints, keys and
  accounts are wired by the person, that any system with an API is an `http` node when the
  integration is missing, and that Connect → Tools can make files.
- **New rules 11 to 15** for the AI: plain work becomes a `task` node with one action per step;
  the agent works from start to finish (the first step after the trigger is an `ai_agent` step,
  the last step reports); one workflow is one kind of work and an employee may own many; a
  missing system still gets its node and a note; office steps use `task` nodes.
- **A secretary routine is understood without a long explanation.** `SECRETARY_ROUTINE` is a
  worked example: schedule at 08:00 Monday to Friday, then the agent, then morning brief, email
  triage, document prep, appointment scheduling, expense tracking, mid-day check-in, end-of-day
  wrap-up and a day report email. `routine_hint()` adds it to the prompt when the words mention
  a secretary, admin, office manager, morning brief or daily routine. Step names like "step",
  "to do" and "office step" map to the new node (`node_key`).
- **The agent is always at the start.** When the plan has no `ai_agent` step and the workflow has
  an agent, `plan_to_flow()` adds an "AI agent runs the workflow" step right after the trigger and
  links the old trigger targets behind it. The plan is otherwise left as the AI wrote it.
- Tests: `tests/workflows/test_workflow_ai.py` (a plain step becomes a task node, step names,
  the agent added at the start, the system and canvas text in the prompt, the secretary example
  appears only when it fits), `tests/services/test_storage_and_executor.py` (task settings and a
  run that records the step), `tests/services/test_mail_nodes.py` and
  `tests/ui/test_assistant_workflow.py` updated for the added agent step. Full suite: 426 tests OK.
- Not tested: a real AI provider call with the new prompt (fake answers only), and the text the
  AI writes for a real secretary routine was not checked against a live model.

### 18. The AI gets hands (Connect → Tools), and an approval is always an agent

- **New tab `Connect → Tools`** (`app/ui/pages/tools_page.py`, `app/services/ai_tools.py`).
  Five switches, all off until the person turns them on: **Run commands**, **Create and edit
  files**, **Word documents**, **PDF documents**, **Excel spreadsheets**. The switch state is
  saved in the project (`settings/tools.json`), so a backup keeps it, and each project has its
  own set.
- **The chat can now do the work.** `app/services/tool_chat.py` asks the provider for JSON:
  `{"reply": "..."}` or `{"tool": "word", "arguments": {...}}`. The app runs the tool, sends
  the result back, and lets the AI continue (at most 6 steps). Every assistant answer shows a
  short line per action, for example "Word documents: Saved report.docx.". Only tools that are
  on are offered, and a tool that is off is refused even when the AI asks for it.
- The AI Assistant tab uses that loop when at least one tool is on, and plain chat when none
  is on. A line under the message box says what the AI may use.
- Commands run in the project's `documents` folder with a 60 s limit; the answer and exit code
  are shown. A file path from the AI can never leave that folder (`..` is refused). Word, PDF
  and Excel files are made with `python-docx`, `reportlab` and `openpyxl` (already in
  `requirements.txt`).
- **The approver is picked, not typed.** When the words are about an approval
  (`approvals`, `authorise`, `sign off`, `permission`), the app adds a **choice** question with
  the project's agents, each shown as name · role · for employee. The chosen agent goes into
  the approval step; when the AI left `approvers` empty, the app fills it with that agent (or
  the agent that owns the workflow). The AI is told that an approval is an agent, because each
  agent asks the employee it works for.
- **No email question any more.** The addresses are on the agent page. An email step the AI
  left without a recipient uses the email of the employee the owning agent works for, and
  `{{owner_email}}` only when that employee has no address.
- The AI prompt is more flexible: any web system is an `http` node, a calculation is a `code`
  node, a repeating job is a `schedule` node, and a name like "the director" matches the agent
  whose role is Director.
- Tests: `tests/services/test_ai_tools.py` (off until on, saved in the project, file is kept
  inside the folder, command runs and its exit code, Word/PDF/Excel files open), 
  `tests/services/test_tool_chat.py` (tool then answer, a tool that is off, no tools, the step
  limit, answer reading) and `tests/ui/test_tools_page.py` (five switches, saved, the tab under
  Connect, the chat picks the tool loop). `tests/workflows/test_workflow_ai.py` now covers the
  approver selector, the picked agent as approver, no address question and the mail recipient.
  Full suite: 420 tests OK.
- Not tested: a real AI provider call that asks for a tool (fake answers only), and the files
  were not opened in Word/Excel/Acrobat on a real Windows screen.

### 17. AI requests name the app, and the agent's role goes to the AI

- **Why the chat failed with `HTTP 403: error code 1010`:** some AI services (Groq for one)
  sit behind a firewall that refuses an unnamed client. The Test connections tab sent
  `User-Agent: OfficeMind` and passed; the chat in `app/services/ai.py` sent no name at all,
  so Python's own name was used and the firewall blocked it. `_post_json()` now sends
  `User-Agent: OfficeMind` and `Accept: application/json` with every request.
- The same name is now sent by the HTTP workflow node (`executor.py`), channel delivery
  (`channels.py`) and Google sign-in (`google_sign_in.py`), so the same block cannot hit them.
- A firewall block is explained in words: "refused the request (HTTP 403, error code 1010).
  The service firewall blocked it. Check the base URL …".
- **The AI now knows the agent's role and the employee it works for.** The AI Assistant tab
  sends the picked agent to `WorkflowAssistant`; `owner_brief()` adds "Its role is …",
  "It works for the employee … and acts for that person" and "Plan only the work that this
  role does" to the system prompt on every turn. A workflow is therefore planned for that
  role, not for a generic worker. Chat uses the provider's API directly, as before.
- Tests: `tests/ai/test_ai.py` (the app name goes with each request, a 1010 answer is
  explained), `tests/workflows/test_workflow_ai.py` (role and employee reach the AI).
  Full suite: 392 tests OK.
- Not tested: a real Groq call (no key here). The header change is checked with a fake
  transport only. Open **Test connections → List the models** again after the update, then
  ask the AI Assistant tab one question.

### 16. Build with AI uses the AI Assistant tab, not a new window

- The **Build with AI** button no longer opens a dialog. `BuilderPage.build_with_ai()` emits
  `ai_build_requested`; the main window opens the **AI Assistant** tab and calls
  `AssistantPage.start_workflow_build()`.
- The whole conversation (questions, answers, the made steps) is shown as chat bubbles in that
  tab. **Send answers** continues the conversation. **Open in builder** emits `flow_ready`, and
  `BuilderPage.open_ai_flow()` saves the `.flow` file and opens it on the canvas.
- `app/ui/pages/workflow_ai_dialog.py` and its test are removed. The AI logic is unchanged
  (`WorkflowAssistant`); `assistant.org_agents()` reads the project's agents from the project's
  agents store, so it sees agents added after start-up.
- One AI provider can serve many agents: the provider list is the Integration list, and when the
  selected agent has `ai_provider_id`, the chat selects that provider. Two agents may point at
  the same provider record.
- The bar above the message box picks the agent that owns the workflow, and names the provider.
  A project with no agent shows a red note and **Open AI Agents**; mail and address questions are
  unchanged.
- **New chat** leaves workflow mode. **Ask AI** in the top bar still opens the same tab normally.
- Tests: `tests/ui/test_assistant_workflow.py` (questions then plan in the chat, flow emitted,
  no-agent button, shared agent provider, provider error in the chat, new chat leaves the mode,
  builder button opens the tab). Full suite: 389 tests OK.
- Not tested: a real AI provider call (no key here). Checked with a fake AI answer only.

### 15. The AI builder asks for the agent and the mail details itself

- `missing_requirements()` in `app/services/workflow_ai.py` returns the questions the app
  needs, not the AI: the owning agent, a ready mailbox (when the words are about mail), and
  the address to write to (when the workflow sends mail and no address was given).
- `WorkflowAssistant` adds these to the AI's own questions on every turn and keeps the answers
  in `facts`. A workflow is only built when both lists are empty, so the AI cannot skip them.
- No agent in the project: the question is blocked, `needs_agent` is set, the chat shows a
  red note and an **Open AI Agents** button (the tab emits `agents_requested`, the page opens
  AI Agents). Nothing is created.
- Mail not ready: the missing mail settings are listed, `needs_mail` is set, and the workflow is
  not created until AI Agents → Channels is finished.
- Mail sends with no address: the person is asked for one; if the plan left the recipient empty,
  `_fill_mail_to()` puts the typed address in the **Send email** node.
  (Section 18 replaces this: no address is asked any more, and the recipient comes from
  the employee the owning agent works for.)
- The chosen agent becomes the flow's owner (`links.agent_id`, `employee_id`, snapshot), and an
  agent step the AI left without an agent uses it. `plan_to_flow` refuses a mail workflow with
  no agent.
- The chat shows a list of agents for the agent question, and keeps every answer in the bubbles.
- Tests: agent question and choices, blocked question with no agents, mail setup and address
  questions, address found in the words, agent step filled from the owner, dialog button and
  choice field, mail plan with an owner. Full suite: 388 tests OK.
- Not tested: a real AI provider answer and a real mailbox (fakes only here).

### 14. Mail steps a workflow (and the AI) can use

- Two built-in nodes: **Send email** (`email_send`) and **Read mailbox** (`email_read`).
  They use the project's own mailbox from AI Agents → Channels, so no API key and no
  extra service are needed.
- `Send email` settings: to, subject, message, files to attach, save result as. Placeholders
  such as `{{name}}` and `{{owner_email}}` are filled from earlier steps.
- `Read mailbox` settings: folder, how many, unread only, mark as read, save as. The messages
  land in the run as `{{mail}}` (each has from, to, subject, date, text, attachments names).
- The executor sends with `smtplib` and reads with `imaplib` through the channel helpers
  (`send_email_smtp`, `fetch_mail`). A test run sends and reads nothing.
- The node panel has a form for both, with the missing pieces named at the bottom.
- The AI prompt lists both nodes, and plain words map to them: "email", "send email" →
  `email_send`; "mailbox", "inbox", "read mail" → `email_read`.
- Tests: `tests/services/test_mail_nodes.py` (catalog, panel checks, dry run, live send with
  a fake sender, no mailbox, no recipient, reading with a fake IMAP server, AI plan).
- Not tested: a real SMTP or IMAP server (no mailbox here).

### 11. Channel secrets live in the project (and in its backup)

- New `ChannelSecrets` (`app/agents/channels.py`): one encrypted record,
  `credentials/channels.json`, holds the SMTP password, IMAP password and the
  WhatsApp token, app secret and verify token.
- It is sealed with the project key like a `.flow` file, so it cannot be read
  outside an open project and it is copied into every `.omb` backup.
- `ChannelConfig.load(store, workspace=...)` reads the project first, then falls
  back to `OFFICEMIND_*` environment variables and Windows Credential Manager
  (older setups keep working; no project open still uses the old place).
- The Channels dialog saves new passwords into the project when one is open.
  An empty box keeps the saved value.
- Tests: `tests/agents/test_channel_project.py` (encrypted on disk, keeps old
  value, a backup and restore keeps the secret).

### 12. Gmail SMTP and IMAP, and every other mail service

- Mail presets in `channels.py`: Gmail, Google Workspace, Outlook / Microsoft
  365, Yahoo, iCloud, Zoho, Fastmail, Proton Mail Bridge and "My own mail
  server". Each fills sending and receiving together.
- IMAP security is a setting: SSL (993) or STARTTLS (143); `open_imap()` picks
  the connection.
- `ChannelConfig.mail_problems()` names what is still missing (server, address,
  password), and the dialog shows that list after saving.
- Each preset carries a short hint, for example the Gmail App password steps.
- Tests: preset values, unknown preset changes nothing, missing pieces, STARTTLS
  connection, and the preset in the dialog.

### 13. A workflow from a sentence, with the AI asking first

- New `app/services/workflow_ai.py` (plain Python, no Qt):
  - `system_prompt()` lists the real node keys, the settings of each node, the
    agents of this project and its integrations;
  - `read_answer()` / `extract_json()` read the AI answer (plain JSON or inside a
    markdown fence) and turn it into questions or a plan;
  - `plan_to_flow()` builds an ordinary `.flow` document: real node types (common
    names such as "agent" or "Wait for approval" are mapped), settings merged
    with the node defaults, approver and agent names matched to this project's
    ids, one column per step, edges with the true/false port, then
    `flows.validate()`;
  - bad steps, unknown approvers and a missing trigger raise a clear message and
    nothing is saved;
  - `WorkflowAssistant` keeps the conversation and sends the answers back.
- New dialog `app/ui/pages/workflow_ai_dialog.py`: pick the AI provider, describe
  the workflow, answer the questions, see the made steps, then Create.
- The Workflows page has a **Build with AI** button; the file is saved and opens
  on the canvas, where it can be changed like any other workflow.
- Tests: `tests/workflows/test_workflow_ai.py` (answer reading, name mapping,
  columns and branches, unknown node, unknown approver, no trigger, save and
  load, ask-then-build) and `tests/ui/test_workflow_ai_dialog.py`.
- Not tested: a real AI provider call (no key here). The dialog and the builder
  were checked with a fake AI answer.

### 0. Sign-in failures now say what to check

- When Google refuses a sign-in, the app shows the code and one line that says
  what to do (`app/services/google_sign_in.py`, `_refusal`).
- `access_denied` says to use the account that owns the Google Cloud project or
  to add the account as a test user.
- `invalid_client`, `redirect_uri_mismatch` and `unsupported_response_type` say
  to check the client ID and the client type (Desktop app).
- `admin_policy_enforced` says to ask the Workspace administrator.
- `invalid_scope` says to add the Sheets permission on the OAuth consent screen.
- Test: `test_a_refused_client_says_what_to_check`.

### 1. White default look

- The default look is now white: white side bar and panels, light grey window
  and canvas, dark text, light borders and stronger status colours.
- The company colour still fills the palette. On a white window, a very light
  company colour is made darker so white text on buttons stays easy to read.
- The workflow canvas and the sign-in screen use the same white look.

### 2. Connector update crash

- `app/ops/connectors.py` has one normalisation path for write limits:
  `limit_values()` returns a plain mapping or a list of clear problems.
  `as_limits()` returns a `Limits` value or raises `ConnectorError`.
- Create, update, persistence and the UI form all use this path.
- `Limits` values, full mappings and partial mappings are accepted. A partial
  mapping keeps the other limits from the saved record.
- Updates that omit limits keep the saved values. Unknown fields are rejected.
- These values are rejected with a clear message: strings, nulls, booleans,
  floats, unknown keys, negative numbers, zero payload and over-large numbers.
- Limits are saved as a plain mapping, so they survive the JSON store round trip.

### 3. Project start screen (new sign-in path)

- After sign-in or registration the app shows the project list, not the setup
  wizard: open a project, create a new one, restore a backup, or change the
  project folder.
- Opening a project asks for its own password. Creating a project asks for a
  name, a folder and a password, then creates the encrypted folder and opens it.
  Restoring a backup asks for the file and its password.
- The signed-in email (and name) is remembered in the app settings on this
  computer. The next launch goes straight to the project list. Sign out forgets
  it.
- The project list is built from real workspace folders. It has an empty state.
- The old setup wizard is no longer on the start path. Its files stay in the
  project.

### 4. Organisation branding

- **Settings → Branding and Colours** sets the organisation name, the logo and
  all 23 interface colours with a colour picker and a hex box per colour.
  Changes apply at once.
- The logo replaces the mark in the sidebar and on the project screen. It must
  be PNG, JPEG or WebP and at most 2 MB.
- Everything is stored in `<project>/settings/branding.ofms`, one readable JSON
  file. A project backup includes it because the `settings` folder is part of
  the workspace.
- Export and import move the file. Reset returns to the OfficeMind default.
- A damaged or missing file does not stop the app; the default look is used.

### 5. Company colour and clearer colour groups

- **Settings → Branding and Colours** has a **Company colour** box at the top.
  Pick one colour and OfficeMind builds all 23 interface colours from it: the
  accent, buttons, panels with a light tint of the colour, the text and the
  canvas. A very dark colour is lifted so white text on buttons stays clear.
- The company colour is saved in the `.ofms` file. It is shown when the file is
  opened again. You can still change any of the 23 colours after.
- The colours are now in six groups with clearer names: Window and panels,
  Lines, Text, Accent, Status, Workflow canvas.

### 6. Light and dark switch removed

- The app now has one look. The sun/moon button is gone from the top bar and
  from the sign-in screen.
- The Dark and Light cards are gone from Settings → Appearance. The page keeps
  the display options: language, text size, density and node labels.
- The `.ofms` file no longer stores a theme name. Old files that still contain
  one load without error; that field is ignored. All colours come from the
  colour editors.

### 7. Collapse button moved to the sidebar edge

- The collapse button no longer sits inside the side bar. It now sits on the
  side bar's right edge: half of it over the edge, half on the page.
- When the side bar is narrow, the logo is centred in it and stays clear of the
  button.
- The same button is used in Settings, so you can collapse and expand the side
  bar from either place. Ctrl+B still works.

### 10. Google Sheets through its MCP server

- New `app/services/mcp.py`: JSON-RPC over HTTP for a remote MCP server. It builds
  `initialize`, `notifications/initialized`, `tools/list` and `tools/call`, sends
  `Accept: application/json, text/event-stream`, repeats the `Mcp-Session-Id` and
  `MCP-Protocol-Version` headers, and reads either JSON or a server-sent event stream.
- The **MCP server** type can now sign in with Google. With **Authentication: OAuth** it
  shows a Google client ID, a client secret, a **Sign in with Google** button and an access
  token, so Google's servers need no copied token. A field can now show for more than one
  value of another field (`when` takes a tuple of pairs in
  `visible_fields`, `app/services/integrations.py`).
- Test actions for **MCP server**: **Start a session**, **List the tools** (starts the
  session first, as the protocol requires) and **Call a tool** with a tool name and JSON
  arguments. A tool list answer adds a **Read the tool list** step with the tool names
  (`app/services/integration_tests.py`).
- New preset **Google Sheets (MCP)** for `https://sheetsmcp.googleapis.com/mcp/v1` with
  OAuth and the `spreadsheets` scope. The Test connections page shows the Google sign-in
  button for a Google Sheets integration and for a Google MCP server, and passes the saved
  scopes.
- Tests: new `tests/integrations/test_mcp.py` (headers, messages, session id, event
  streams, tool names, arguments), MCP session and tool-call cases in
  `tests/integrations/test_integration_tests.py`, and a preset case.

### 9. Google Sheets: sign-in button and preset

- New integration type **Google Sheets** (`app/services/integrations.py`) with a
  **Sign in with Google** button. New field kind `signin`, so a type can carry a button
  instead of a value (`app/ui/pages/integration_dialog.py`).
- `app/services/google_sign_in.py` runs the OAuth 2.0 loopback flow with PKCE: it opens
  Google's consent page, receives the code on `http://127.0.0.1:<port>/`, exchanges it at
  `https://oauth2.googleapis.com/token`, and gets fresh access tokens later from the saved
  refresh token. The window is `app/ui/google_sign_in_dialog.py`; it runs on a worker thread
  with a Cancel button.
- Three tests in the Test connections tab: **Read a range**, **Add a row**, **List the tabs**
  (`https://sheets.googleapis.com/v4/spreadsheets/...`). A **Google Sheets** preset is in the
  preset menu and `KIND_FOR_TYPE` maps the type to `HTTP API`.
- The Test connections page shows a **Sign in with Google** button for a Google Sheets
  integration; it saves the new tokens on the integration.
- Tests: `tests/integrations/test_google_sign_in.py` (PKCE, consent address, code exchange,
  refresh, fallback to a saved token, the whole local flow with a browser stand-in),
  Google Sheets cases in `tests/integrations/test_integration_tests.py`, and page / dialog
  cases in `tests/ui`.

### 8. Email tab removed, Test connections tab added

- The **Email** tab and `app/ui/pages/email.py` are removed from the sidebar and the page stack.
- **Connect → Test connections** replaces it (`app/ui/pages/integration_tests.py`,
  `app/services/integration_tests.py`). It tests a saved integration with the person's own
  inputs and shows every step and the system's answer.
- Tests cover payment, status, balance, bank sign-in, transactions, MCP tools, AI models and
  prompts, database reachability, messages, webhooks and custom requests. Presets cover
  PayChangu, Airtel Money, TNM Mpamba, a bank, IFMIS, Sage Intacct, Sage Pastel, QuickBooks,
  Xero, MCP, database and AI model. Secrets never appear in a step.
- New integration type **Sage Intacct** (`app/services/integrations.py`) for the XML API. The
  test tab sends `getAPISession`, `<read>`, `<query>` or any XML function you paste, with the
  login block, to the Intacct gateway. An `<errormessage>` in a 200 answer fails the test.
- `TestInput` gained `multiline`, so the function XML is typed in a small text box.

### 25. Run folders, the background mail service and channel tests

- **Every live run makes its folders first.** `office_files.ensure_run_folders()` makes
  `documents/<job>/`, `documents/<job>/reports/` and `documents/reports/` before the first
  step, so a document always has its place. The job folder is the position of the agent's
  employee in small letters: `Secretary` → `documents/secretary/`.
- **The AI chooses the subfolder.** The assistant prompt and the workflow prompt now say to
  put each file in the folder that fits it: `reports/` for reports and summaries, `letters/`,
  `invoices/`, `forms/`. The app makes every folder the AI names.
- **The mail and message service runs in the background.** `app/ui/scheduler.py` is now one
  long-lived worker thread that ticks the mail clock every 20 seconds while the app is open.
  It reads the inbox for approval answers and continues an approved run, so the desktop does
  not need to be touched. A failing tick never stops the thread.
- **Settings → Channels has a test for each channel.** **Send test email** sends one email and
  logs in to IMAP, then says what worked and what failed. **Send test WhatsApp message** sends
  one message through WhatsApp Cloud or the chosen messaging integration. Both run off the UI
  thread (`ChannelTestWorker`), and both use the saved settings, so save before testing.
- **A bare attachment name is found in more places.** The email step looks in
  `documents/<job>/reports/`, `documents/<job>/` and the older `documents/<job>_agent_documents/`.
- **An approval answer from an address that is not in the staff list still counts** when the
  address is one of the approvers saved on the request.
- Tests: `tests/services/test_schedule_and_auto.py` covers the new folders, the mail test
  (send and IMAP login, a failed send) and the message test. 109 service tests pass.

### 26. One shared approvals table in a real database

- **The table in the middle.** `app/services/approval_table.py` keeps one approvals table for
  every agent in the project. Engines: PostgreSQL, MySQL, SQLite, Google Sheets (through a saved
  Google Sheets integration) and a CSV spreadsheet.
- **The app creates the table.** `ensure_table()` runs `CREATE TABLE IF NOT EXISTS` with a fixed
  schema: `id` (primary key), `flow_id`, `flow_name`, `run_id`, `node_id`, `title`, `message`,
  `mode`, `status`, `approvers` (JSON), `current_approver`, `decided_by`, `decided_at`, `comment`,
  `due`, `on_timeout`, `escalated_to`, `resumed`, `created`, `updated`, `context` (JSON), plus a
  status index on PostgreSQL and MySQL. A CSV file gets the header row; a Google Sheet gets the
  header row in row 1.
- **Every request and decision is written.** `ApprovalStore` now saves each request, decision and
  timeout to the table (`INSERT … ON CONFLICT` / `ON DUPLICATE KEY UPDATE`). A table problem is
  kept as a note on the page, never raised into the workflow.
- **A decision made in the database counts.** `ApprovalStore.pull_decisions()` reads the table
  every tick and applies `approved` / `rejected` rows to the waiting request, so a person can
  decide in the database and the workflow goes on.
- **The decision is emailed back.** `send_decision_email()` sends "Approval ap_xxx APPROVED" to
  the mailbox the agents send from (`mail_from` or `smtp_user`). It runs once per request
  (`decision_sent`), from `AutoRunner.notify_decisions()` and from the Approvals page.
- **The Approvals page is real now.** It lists the project's approval files instead of sample
  data, and **Approve** / **Reject** save the answer, write it to the table and send the email
  off the UI thread.
- **Settings → Channels:** a fourth tab, *4. Approvals table*, sets the engine, server, port,
  database, user, password (kept in the project, encrypted), table name, file, Google Sheets
  integration and tab. Saving creates the table. The page shows the table state and has a
  **Create approvals table** button that runs off the UI thread.
- **The workflow prompt** now says the shared approvals table is used and created by the app.
- Tests: `tests/services/test_approval_table.py` covers the schema, an insert and an update,
  the CSV shape, the store→table→decision→workflow bridge, a broken table that only reports,
  and the decision email. 118 service tests pass.

### 27. The approvals database moved to the Database node

- **Out of Channels and out of Settings.** The *4. Approvals table* tab in Settings → Channels
  is gone, and the separate Settings → **Approvals database** page is gone too. Channels holds
  email and messaging only.
- **The Database node now carries it.** Open the Database node of the workflow. The node has a
  **Database type** list (SQLite, PostgreSQL, MySQL, Google Sheets, CSV file), one **Connection
  address** field and the tick *Write the approval requests and decisions to this database*.
  A local file and an online server both work, for example `data/officemind.db`,
  `sqlite:///data/officemind.db`, `postgresql://user:password@server:5432/database` or
  `mysql://user:password@server:3306/database`.
- **The node itself uses the same address.** Its Read, Insert, Update, Delete and Custom SQL
  actions now run on SQLite, PostgreSQL or MySQL. The server address is split into host, port,
  database, user and password by `split_url()`.
- **Table creation is a choice.** *AI makes the table* (the default) builds the table from the
  columns and values of the row. *I add the columns* shows a column list with a type for each
  column (Text, Number, Date, Yes/No) and makes the table with those columns.
- **One shared table for approvals.** The app finds the Database node that is ticked for
  approvals in any workflow of the project and uses it for every agent. The approvals table is
  still made automatically with its own columns, and a decision made in the database is read
  back at the next tick. An older project that saved the Settings page keeps those settings.
- **The password stays in the flow file** (sealed by the project), not in `agents.db`.
- **Checks:** `compileall` and the service tests pass, including new tests for a node that holds
  the approvals table, a local address with and without the `sqlite://` part, manual table
  columns and the URL parts. No live PostgreSQL, MySQL, Google Sheets or shared CSV server was
  used here.

### 33. The engine runs as a service, and the window is its client

- **New `service_main.py`.** It never imports PySide6. It opens the project, starts the worker
  queue (with `recover()`), the trigger listeners, the tick loop every 20 s, the answer page and
  the online sync. So a schedule, an approval answer and a timeout keep working after the window
  closes.
- **Local API only.** The service listens on `127.0.0.1` and needs a token from
  `settings/service_token` in the `Authorization: Bearer` header. Routes: `status`, `approvals`,
  `approvals/decide`, `runs`, `runs/cancel`, `tick`, `sync`, `reload`, `shutdown`, and `health`.
  The client is `app/services/service_api.py`.
- **One writer, one lock.** `settings/service.lock` holds the pid and the port. A second service
  on the same project refuses to start. When a service answers for the project, the window does
  not start the queue or the listeners, so nothing runs twice.
- **Unlock without a person.** `python service_main.py --workspace PATH --save-key` keeps the
  project password in `settings/service_key.bin`, encrypted by Windows DPAPI for that Windows
  account. `--password` and `OFFICEMIND_WORKSPACE_PASSWORD` also work. macOS and Linux need
  their store added; on those systems the option is refused with a clear message.
- **Commands:** `--status`, `--stop`, `--forget-key`, `--port`, `--interval`, `--log`. The log
  rotates at 1 MB, 5 files, in `settings/service.log`.
- **Tests:** `tests/services/test_service_api.py` covers the token, the health route, status, a
  refused second service, a decision through the API, a second decision on the same request, and
  the lock at stop. 6 tests pass.
- **Still open from the plan:** the OS service install (Windows service, launchd, systemd), the
  UI commands to start the service and to show its live status, idempotent resume as a keyed job,
  encrypted key storage on macOS and Linux, and the Phase 2 work (hosted gateway as the main
  approver path, document-bound approvals, staff directory, backups, alerts, migrations).

## Not done

- Sign-in is not connected to the company authentication API yet. The form
  checks the email format and the password presence only. The README explains
  the two handler methods to replace when the API is ready.
- Sign-in database code is not in the desktop app. Auth stays a separate Python API. (The
  approvals table is a separate feature and uses its own database.)
- Password reset, email verification and MFA are not part of this screen.
- Owner administration, licences and installation heartbeat are not part of
  this build.

## Tests run

| Check | Result |
| --- | --- |
| `python -m compileall -q app tests main.py` | pass |
| `python -m unittest discover tests/ops` | pass (63 tests) |
| `python -m unittest discover tests/ai` | pass (6 tests) |
| `python -m unittest discover tests/agents` | pass (41 tests) |
| `python -m unittest discover tests/integrations` | pass (41 tests) |
| `python -m unittest tests.services.test_approval_online tests.services.test_skills` | pass (11 tests) |
| `python -m unittest tests.ui.test_assistant_skills` | pass (6 tests) |
| `python -m unittest discover tests/services` | pass (30 tests) |
| `python -m unittest discover tests/workspace` | pass (34 tests) |
| `QT_QPA_PLATFORM=offscreen python -m unittest discover tests/workflows` | pass (2 tests) |
| `QT_QPA_PLATFORM=offscreen python -m unittest discover tests/ui` | pass (83 tests) |

The screen tests prove the flow in an offscreen window: sign-in moves to the
project list, a saved session skips sign-in, sign out clears it, a project is
created and listed. They do not prove a real server sign-in.

## Not tested

- No live authentication API, PostgreSQL or IFMIS/bank/Sage connection.
- The Test connections tab was checked offscreen with a fake transport only. No
  live PayChangu, Airtel Money, TNM Mpamba, bank, IFMIS, Sage, QuickBooks or MCP
  request was sent.
- No live PostgreSQL, MySQL, Google Sheets or shared-folder CSV table was used. The
  approvals table was tested with a SQLite file and a local CSV file only.
- The Windows build and installer were not made.
- Colour changes were not checked on a real Windows screen. The screen was
  rendered offscreen only.
- Connectors run in simulation unless a gateway URL is configured.
