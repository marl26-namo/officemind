"""Page data. Everything starts empty: a new project has no demo records."""

# id, workflow, trigger integration key, status, started, duration, steps
EXECUTIONS = []

STEP_NAMES = []

# id, title, requester, workflow, amount, source key, due, note
APPROVALS = []

# sender, subject, preview, time, ai tag, tone, unread
EMAILS = []

# name, type, source key, status, tone, confidence, updated
DOCUMENTS = []

CHART_DAYS = ["Nov 23", "24", "25", "26", "27", "28", "29", "30", "Dec 1", "2", "3", "4", "5", "6"]
CHART_DATA = [(0, 0)] * len(CHART_DAYS)


# ---------------------------------------------------------------- organisation (UI demo, in memory)
# The organisation structure drives workflows: every workflow is assigned to one
# AI agent, and every agent stands in for one employee's job in the structure.

# id, name, job title, department, reports to (employee id or "")
EMPLOYEES = []

# Each agent is mapped to exactly one employee.
AGENTS = []

# Workflow status: running, active, paused, draft, failed.
# Workflows themselves are .flow files in the workspace folder (see app/services/flows.py).
WORKFLOW_STATUS = {  # status -> (label, badge tone)
    "running": ("Running", "accent"), "active": ("Active", "ok"), "paused": ("Paused", "neutral"),
    "draft": ("Draft", "violet"), "failed": ("Failed", "err"),
}

WORKFLOW_TRIGGERS = [("webhook", "When data arrives (webhook)"), ("schedule", "On a schedule"),
                     ("message", "When a message arrives"), ("manual", "When started by hand")]


def employee(emp_id: str) -> dict:
    return next((e for e in EMPLOYEES if e["id"] == emp_id), {})


def agent(agent_id: str) -> dict:
    return next((a for a in AGENTS if a["id"] == agent_id), {})


def agent_employee(agent_id: str) -> dict:
    return employee(agent(agent_id).get("employee_id", ""))


def sync_org(store) -> None:
    """Fill EMPLOYEES and AGENTS from the organisation store (the AI Agents page data).

    Workflows pick their agent from these lists, so they must mirror what was created
    on the AI Agents page. Lists are updated in place so existing references stay valid.
    """
    EMPLOYEES[:] = [dict(e) for e in store.list_employees()]
    AGENTS[:] = [{"id": a["id"], "name": a["name"], "employee_id": a["employee_id"],
                  "role": a.get("role", ""), "enabled": a.get("enabled", True)}
                 for a in store.list_agents()]
