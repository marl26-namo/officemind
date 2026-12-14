"""The skills of the AI Assistant.

A skill is a short prompt for one common office job. The person picks a skill in
the assistant, the skill fills the composer, and the person adds the details. The
skills are only text: they need no provider and no connection, so the list always
works.

No Qt here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    key: str
    name: str
    group: str
    hint: str
    icon: str
    prompt: str


GROUPS = ("Write", "Communicate", "Analyse", "Plan", "Automate")

SKILLS: tuple[Skill, ...] = (
    # -- Write ---------------------------------------------------------------
    Skill("report", "Report", "Write",
          "A full report with headings and a summary.", "document",
          "Write a report about {topic}. Use headings, a short summary, the main facts, "
          "and a clear recommendation. Save it as a Word file in reports/."),
    Skill("summary", "Summary", "Write",
          "Shorten a long text and keep the key points.", "fileText",
          "Summarise the text below in a short answer with the key points as a list. "
          "Keep the names, dates and numbers.\n\n{text}"),
    Skill("email_reply", "Email reply", "Communicate",
          "A polite answer to an email you paste.", "mail",
          "Write a clear and polite email reply to this message. Say yes, no or what "
          "you need, and ask for the next step.\n\n{email}"),
    Skill("meeting_minutes", "Meeting minutes", "Write",
          "Notes with decisions and actions.", "calendar",
          "Write the minutes of this meeting: who was there, what was decided, the "
          "actions with the owner and the date, and the next meeting.\n\n{notes}"),
    Skill("letter", "Letter", "Write",
          "A formal letter to a company or office.", "mail",
          "Write a formal letter about {topic}. Use a clear subject, a short body and a "
          "polite close. Save it as a Word file in letters/."),
    Skill("proposal", "Proposal", "Write",
          "A proposal with scope, price and timing.", "document",
          "Write a business proposal for {topic}: the need, the work, the price, the "
          "timeline and the conditions. Save it as a PDF in reports/."),
    Skill("policy", "Policy or procedure", "Write",
          "Steps that people must follow.", "shield",
          "Write a policy about {topic}. Give the purpose, the rules, the steps, who is "
          "responsible, and what happens when someone does not follow it."),
    Skill("minutes_table", "Action table", "Write",
          "Turn notes into a table of owners and dates.", "grid",
          "Turn these notes into a table with the columns Action, Owner, Due date and "
          "Status. Save it as an Excel file in reports/.\n\n{notes}"),
    Skill("translate", "Translate", "Communicate",
          "Translate a text and keep the tone.", "globe",
          "Translate the text below into {language}. Keep the names, the numbers and the "
          "tone. Show the translation only.\n\n{text}"),
    Skill("rewrite", "Rewrite", "Write",
          "Make a text shorter, clearer or more formal.", "wand",
          "Rewrite the text below so it is short, clear and formal. Keep the facts. Say "
          "what you changed in one line.\n\n{text}"),
    # -- Analyse -------------------------------------------------------------
    Skill("spreadsheet", "Spreadsheet", "Analyse",
          "A workbook with data, sums and a chart.", "table",
          "Make an Excel workbook for {topic}. Add the columns, some example rows, the "
          "sums and a chart. Save it in reports/."),
    Skill("data_check", "Check data", "Analyse",
          "Find errors and gaps in a list or table.", "search",
          "Check this data for missing values, double rows, wrong dates and wrong "
          "amounts. List each problem with the row and a suggestion.\n\n{data}"),
    Skill("compare", "Compare options", "Analyse",
          "A table of the good and bad points.", "columns",
          "Compare these options: {options}. Make a table with the good points, the bad "
          "points, the cost and your recommendation."),
    Skill("costs", "Costs", "Analyse",
          "Add up costs and show the total.", "calculator",
          "Add up these costs, show the total and the share of each item. Say which item "
          "costs the most. Save the table as an Excel file in reports/.\n\n{costs}"),
    Skill("pdf_extract", "Read a PDF", "Analyse",
          "Take the key facts from a PDF file.", "fileText",
          "Read the PDF file {path}. Give the key facts, the dates, the amounts and the "
          "names. Say what is missing."),
    Skill("survey", "Survey answers", "Analyse",
          "Sum up the answers of a form or survey.", "chart",
          "Sum up these survey answers: the number of answers, the main results, the "
          "problems people named, and one action for each problem.\n\n{answers}"),
    # -- Communicate ---------------------------------------------------------
    Skill("customer_reply", "Customer reply", "Communicate",
          "Answer a customer about a problem or a refund.", "chat",
          "Write a customer reply about {problem}. Be sorry, say what happens next, and "
          "give the date or the amount. Keep it short."),
    Skill("follow_up", "Follow up", "Communicate",
          "A reminder that is polite and clear.", "bell",
          "Write a polite follow-up message about {topic}. Remind the person of the "
          "date, ask for the answer, and say what you will do next."),
    Skill("announcement", "Announcement", "Communicate",
          "A short message for the whole team.", "megaphone",
          "Write a short announcement about {topic} for the team. Say what changes, "
          "when, and who to ask."),
    Skill("apology", "Apology", "Communicate",
          "Say sorry and give a fix.", "shield",
          "Write an apology about {problem}. Say what went wrong, what you changed so it "
          "does not happen again, and the date of the fix."),
    # -- Plan ----------------------------------------------------------------
    Skill("plan", "Plan the work", "Plan",
          "Steps, owners and dates for a goal.", "target",
          "Make a plan for {goal}. Give the steps in order, the owner of each step, the "
          "date and the risk. Save it as a Word file in reports/."),
    Skill("agenda", "Meeting agenda", "Plan",
          "Topics and times for a meeting.", "calendar",
          "Write the agenda for a meeting about {topic}. Give each topic, the minutes, "
          "the owner and what the people must decide."),
    Skill("checklist", "Checklist", "Plan",
          "A list to tick before you finish.", "tick",
          "Write a checklist for {task}. Group the items in the order of the work, and "
          "add a line for the person who checks."),
    Skill("risk", "Risks", "Plan",
          "What can go wrong and what to do.", "warning",
          "List the risks of {plan}. For each risk: how likely it is, how bad it is, and "
          "what to do about it."),
    # -- Automate ------------------------------------------------------------
    Skill("workflow", "Build a workflow", "Automate",
          "Let the AI make a workflow on the canvas.", "workflow",
          "Create a workflow that {task}. Choose the trigger, the steps, the agent and "
          "the approver from the project files."),
    Skill("schedule", "Schedule a job", "Automate",
          "Run work at a set time.", "clock",
          "Make a workflow that runs every {when} and does this: {task}."),
    Skill("approval_flow", "Approval flow", "Automate",
          "Ask a person to approve before the next step.", "shield",
          "Make a workflow that asks {approver} to approve {request} and goes on only "
          "when the request is approved."),
    Skill("webhook_flow", "Web form to database", "Automate",
          "Take a web form and send the data to the database.", "bolt",
          "Make a workflow with a webhook trigger that takes the form data and sends it "
          "to the approvals database."),
)


def all_skills() -> tuple[Skill, ...]:
    """Every skill, in the order of the groups."""
    return SKILLS


def search(text: str) -> list[Skill]:
    """The skills whose name, group, hint or prompt holds the text."""
    needle = str(text or "").strip().lower()
    if not needle:
        return list(SKILLS)
    out = []
    for skill in SKILLS:
        blob = f"{skill.name} {skill.group} {skill.hint} {skill.prompt}".lower()
        if needle in blob:
            out.append(skill)
    return out


def get(key: str) -> Skill | None:
    for skill in SKILLS:
        if skill.key == key:
            return skill
    return None


def grouped() -> list[tuple[str, list[Skill]]]:
    """The skills by group, with only the groups that have skills."""
    return [(group, [s for s in SKILLS if s.group == group]) for group in GROUPS
            if any(s.group == group for s in SKILLS)]


def prompt_for(key: str) -> str:
    """The text a skill puts in the composer, or '' for an unknown key."""
    skill = get(key)
    return skill.prompt if skill else ""


__all__ = ["GROUPS", "SKILLS", "Skill", "all_skills", "get", "grouped", "prompt_for", "search"]
