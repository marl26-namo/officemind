"""Static demo data used by the pages (UI only, no backend)."""

# id, workflow, trigger integration key, status, started, duration, steps
EXECUTIONS = [
    ("#4821", "Invoice intake & approval", "webhook", "success", "Today 21:14", "12.4 s", 7),
    ("#4820", "WhatsApp customer replies", "whatsapp", "success", "Today 21:02", "3.1 s", 4),
    ("#4819", "Monthly payroll export", "schedule", "running", "Today 20:58", "48 s", 9),
    ("#4818", "Tax notice triage", "http_api", "error", "Today 20:31", "7.9 s", 5),
    ("#4817", "Contract signature chase", "http_api", "success", "Today 19:47", "5.2 s", 6),
    ("#4816", "Bank feed reconciliation", "online_banking_api", "success", "Today 18:20", "31.6 s", 8),
    ("#4815", "Expense receipts to ledger", "http_api", "waiting", "Today 17:05", "—", 6),
    ("#4814", "Invoice intake & approval", "webhook", "success", "Today 16:44", "11.8 s", 7),
    ("#4813", "Supplier onboarding", "webhook", "error", "Today 15:12", "2.4 s", 3),
    ("#4812", "Weekly KPI deck", "schedule", "success", "Today 09:00", "22.0 s", 5),
]

STEP_NAMES = [
    ("webhook", "New invoice email"), ("ai_agent", "Extract fields"), ("if", "Amount over 5,000?"),
    ("whatsapp", "Request approval"), ("online_banking_api", "Create bill"), ("postgresql", "Log to ledger"),
    ("slack", "Notify finance"), ("http_api", "Send confirmation"), ("http_api", "Archive PDF"),
]

# id, title, requester, workflow, amount, source key, due, note
APPROVALS = [
    ("AP-311", "Supplier invoice — Northwind Logistics", "Chipo Banda", "Invoice intake & approval",
     "$ 48,200", "online_banking_api", "Due in 3 h", "Amount is above the 5,000 USD auto-approve limit."),
    ("AP-310", "Contract renewal — Lakeview Offices", "Tendai Moyo", "Contract signature chase",
     "Lease · 12 mo", "http_api", "Due today", "Rent up 6% vs. the previous term. AI flagged clause 7.2."),
    ("AP-309", "Payroll run — November", "Finance bot", "Monthly payroll export",
     "$ 38,400", "postgresql", "Due tomorrow", "Matches headcount; 2 new joiners, 1 leaver."),
    ("AP-308", "VAT return submission", "Grace Phiri", "Tax notice triage",
     "$ 12,600", "http_api", "Due in 2 days", "Figures reconciled with the ledger. Ready to file."),
    ("AP-307", "Marketing spend — Q1 campaign", "Daniel Kachingwe", "Expense receipts to ledger",
     "$ 21,500", "http_api", "Due in 4 days", "Over department budget by 4%."),
]

# sender, subject, preview, time, ai tag, tone, unread
EMAILS = [
    ("Northwind Logistics", "Invoice INV-20418 for November deliveries",
     "Hi team, please find attached our invoice for November…", "21:14", "Invoice", "accent", True),
    ("Lakeview Offices", "Lease renewal — signature requested",
     "Attached is the renewal agreement. Please review clause 7…", "19:47", "Contract", "violet", True),
    ("Revenue Authority", "Notice: VAT filing period closing",
     "This is a reminder that your return for period 11 is due…", "18:02", "Government", "warn", False),
    ("Grace Phiri", "Re: Q4 budget numbers",
     "Thanks — I've updated the sheet. Can you confirm the totals?", "16:30", "Needs reply", "info", True),
    ("Stripe", "Your payout of $3,240.00 is on the way",
     "Your payout will arrive in your bank account on…", "14:11", "Finance", "ok", False),
    ("Adobe Sign", "Completed: Supplier agreement — Orbit Foods",
     "All parties have signed. The final document is attached…", "11:25", "Signed", "ok", False),
]

# name, type, source key, status, tone, confidence, updated
DOCUMENTS = [
    ("INV-20418 Northwind.pdf", "Invoice", "webhook", "Needs review", "warn", "91%", "2 min ago"),
    ("Lease renewal Lakeview.docx", "Contract", "http_api", "Awaiting signature", "info", "97%", "28 min ago"),
    ("Receipt — Fuel station.jpg", "Receipt", "whatsapp", "Filed", "ok", "99%", "1 h ago"),
    ("VAT return period 11.xlsx", "Tax form", "postgresql", "Filed", "ok", "100%", "3 h ago"),
    ("Payslips November.zip", "Payroll", "http_api", "Processing", "accent", "—", "3 h ago"),
    ("Supplier agreement Orbit.pdf", "Contract", "http_api", "Filed", "ok", "98%", "Yesterday"),
    ("Bank statement Oct.pdf", "Statement", "online_banking_api", "Needs review", "warn", "88%", "Yesterday"),
]

CHART_DAYS = ["Nov 23", "24", "25", "26", "27", "28", "29", "30", "Dec 1", "2", "3", "4", "5", "6"]
CHART_DATA = [(62, 3), (71, 2), (84, 5), (90, 4), (77, 6), (35, 1), (28, 0),
              (88, 3), (97, 5), (104, 4), (96, 7), (112, 3), (58, 2), (41, 1)]


# ---------------------------------------------------------------- organisation (UI demo, in memory)
# The organisation structure drives workflows: every workflow is assigned to one
# AI agent, and every agent stands in for one employee's job in the structure.

# id, name, job title, department, reports to (employee id or "")
EMPLOYEES = [
    {"id": "emp-alinafe", "name": "Alinafe Chirwa", "position": "Head of Finance",
     "department": "Finance", "manager_id": ""},
    {"id": "emp-chipo", "name": "Chipo Banda", "position": "Finance Officer",
     "department": "Finance", "manager_id": "emp-alinafe"},
    {"id": "emp-grace", "name": "Grace Phiri", "position": "Tax Accountant",
     "department": "Finance", "manager_id": "emp-alinafe"},
    {"id": "emp-tendai", "name": "Tendai Moyo", "position": "Procurement Manager",
     "department": "Operations", "manager_id": ""},
    {"id": "emp-mphatso", "name": "Mphatso Nkhoma", "position": "HR Officer",
     "department": "Human Resources", "manager_id": ""},
    {"id": "emp-thoko", "name": "Thoko Mwale", "position": "Customer Service Lead",
     "department": "Retail Banking", "manager_id": ""},
]

# Each agent is mapped to exactly one employee.
AGENTS = [
    {"id": "ag-finance", "name": "Finance Officer Agent", "employee_id": "emp-chipo"},
    {"id": "ag-headfin", "name": "Head of Finance Agent", "employee_id": "emp-alinafe"},
    {"id": "ag-tax", "name": "Tax Accountant Agent", "employee_id": "emp-grace"},
    {"id": "ag-procure", "name": "Procurement Agent", "employee_id": "emp-tendai"},
    {"id": "ag-hr", "name": "HR Officer Agent", "employee_id": "emp-mphatso"},
    {"id": "ag-service", "name": "Customer Service Agent", "employee_id": "emp-thoko"},
]

# Workflow status: running, active, paused, draft, failed
WORKFLOWS = [
    {"id": "wf-invoice", "name": "Invoice intake & approval", "agent_id": "ag-finance",
     "trigger": "webhook", "status": "running", "last_run": "Today 21:14", "runs": 182},
    {"id": "wf-whatsapp", "name": "WhatsApp customer replies", "agent_id": "ag-service",
     "trigger": "whatsapp", "status": "active", "last_run": "Today 21:02", "runs": 1240},
    {"id": "wf-payroll", "name": "Monthly payroll export", "agent_id": "ag-hr",
     "trigger": "schedule", "status": "running", "last_run": "Today 20:58", "runs": 11},
    {"id": "wf-tax", "name": "Tax notice triage", "agent_id": "ag-tax",
     "trigger": "http_api", "status": "failed", "last_run": "Today 20:31", "runs": 46},
    {"id": "wf-bankfeed", "name": "Bank feed reconciliation", "agent_id": "ag-headfin",
     "trigger": "schedule", "status": "active", "last_run": "Today 18:20", "runs": 310},
    {"id": "wf-supplier", "name": "Supplier onboarding", "agent_id": "ag-procure",
     "trigger": "webhook", "status": "paused", "last_run": "Today 15:12", "runs": 27},
    {"id": "wf-leave", "name": "Leave request approval", "agent_id": "ag-hr",
     "trigger": "manual", "status": "draft", "last_run": "Never", "runs": 0},
]

WORKFLOW_STATUS = {  # status -> (label, badge tone)
    "running": ("Running", "accent"), "active": ("Active", "ok"), "paused": ("Paused", "neutral"),
    "draft": ("Draft", "violet"), "failed": ("Failed", "err"),
}

WORKFLOW_TRIGGERS = [("webhook", "When data arrives (webhook)"), ("schedule", "On a schedule"),
                     ("whatsapp", "When a WhatsApp message arrives"), ("manual", "When started by hand")]


def employee(emp_id: str) -> dict:
    return next((e for e in EMPLOYEES if e["id"] == emp_id), {})


def agent(agent_id: str) -> dict:
    return next((a for a in AGENTS if a["id"] == agent_id), {})


def agent_employee(agent_id: str) -> dict:
    return employee(agent(agent_id).get("employee_id", ""))
