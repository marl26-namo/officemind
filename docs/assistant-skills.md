# AI Assistant skills

The AI Assistant has a **Skills** list in its left panel. A skill is a ready
prompt for one common office job. Click a skill, and its prompt fills the
composer; add the names, dates or pasted text, then send.

The chat looks and works like a normal chat: your message on the right, the
answer on the left, the activity card while the AI works, and the saved chats
under **RECENT**. A skill changes only the words in the composer, so every
provider and every tool switch still works.

The list has 28 skills in five groups:

- **Write** - report, summary, meeting minutes, letter, proposal, policy, action
  table, rewrite;
- **Communicate** - email reply, customer reply, follow-up, announcement,
  apology, translate;
- **Analyse** - spreadsheet, check data, compare options, costs, read a PDF,
  survey answers;
- **Plan** - plan the work, agenda, checklist, risks;
- **Automate** - build a workflow, schedule a job, approval flow, web form to
  database.

Places in a prompt like `{topic}`, `{text}` or `{email}` are for the person to
replace with their own words.

Code: `app/services/skills.py` (`SKILLS`, `search`, `get`, `prompt_for`,
`grouped`). The panel is in `app/ui/pages/assistant.py`.
