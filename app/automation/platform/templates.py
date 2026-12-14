"""Workflow templates: a ready starting point for a common job.

A template is plain data: a list of steps, their settings and their connections.
``build`` makes a normal ``.flow`` document from it with fresh ids, so the new
workflow is like any other and can be edited freely.

Plain Python, no Qt.
"""
from __future__ import annotations

import copy

from ...services import flows, node_config

# (key, name, config overrides, subtitle)
def _step_key(key: str, name: str, config: dict | None = None,
              subtitle: str = "") -> dict:
    return {"key": key, "name": name, "config": dict(config or {}), "subtitle": subtitle}


TEMPLATES: tuple[dict, ...] = (
    {
        "id": "daily-summary",
        "name": "Daily summary email",
        "category": "Reporting",
        "description": "Every morning, collect the day's work and email a short summary.",
        "trigger": "schedule",
        "steps": (
            _step_key("schedule", "Every morning", {"mode": "Daily", "times": ["09:00"]},
                      "Daily at 09:00"),
            _step_key("ai_summarize", "Write the summary",
                      {"source": "{{rows}}", "save_as": "summary"}),
            _step_key("email_send", "Send the summary",
                      {"to": "{{owner_email}}", "subject": "Daily summary",
                       "body": "{{summary}}"}),
        ),
    },
    {
        "id": "webhook-alert",
        "name": "Webhook alert",
        "category": "Alerts",
        "description": "When a web request arrives, save its fields and email an alert.",
        "trigger": "webhook",
        "steps": (
            _step_key("webhook", "When a request arrives", {}),
            _step_key("set_variables", "Read the fields",
                      {"values": [{"name": "message", "value": "{{body.message}}"}]}),
            _step_key("email_send", "Email the alert",
                      {"to": "{{owner_email}}", "subject": "Alert: {{message}}",
                       "body": "{{body}}"}),
        ),
    },
    {
        "id": "new-employee",
        "name": "New employee welcome",
        "category": "People",
        "description": "Send one welcome email for each new employee in a list.",
        "trigger": "manual",
        "steps": (
            _step_key("manual", "Start", {}, "Trigger"),
            _step_key("db_event", "Get new employees", {"save_as": "rows"}),
            _step_key("loop", "For each employee", {"source": "{{rows}}", "save_as": "items"},
                      "Each item"),
            _step_key("email_send", "Send the welcome email",
                      {"to": "{{item.email}}", "subject": "Welcome to the team",
                       "body": "Hello {{item.name}},\n\nWelcome aboard."}),
        ),
        "links": ((0, 1), (1, 2), (2, 3)),
    },
    {
        "id": "approval-request",
        "name": "Approval request",
        "category": "Approvals",
        "description": "Ask a manager to approve a request and email the answer to the owner.",
        "trigger": "manual",
        "steps": (
            _step_key("manual", "Start", {}, "Trigger"),
            _step_key("approval", "Ask for approval",
                      {"title": "Approve this request", "approvers": "",
                       "save_as": "approval"}),
            _step_key("email_send", "Send the decision",
                      {"to": "{{owner_email}}", "subject": "Approval decision",
                       "body": "The request is {{approval.status}}."}),
        ),
    },
    {
        "id": "invoice-reminder",
        "name": "Invoice reminder",
        "category": "Finance",
        "description": "Every week, list overdue invoices and remind the customer.",
        "trigger": "schedule",
        "steps": (
            _step_key("schedule", "Every Monday",
                      {"mode": "Weekly", "days": ["Mon"], "times": ["08:00"]},
                      "Weekly at 08:00"),
            _step_key("db_event", "Find overdue invoices", {"save_as": "rows"}),
            _step_key("loop", "For each invoice", {"source": "{{rows}}", "save_as": "items"}),
            _step_key("email_send", "Send the reminder",
                      {"to": "{{item.email}}", "subject": "Invoice {{item.number}} is due",
                       "body": "Please pay invoice {{item.number}}."}),
        ),
        "links": ((0, 1), (1, 2), (2, 3)),
    },
    {
        "id": "document-draft",
        "name": "Document draft",
        "category": "Documents",
        "description": "Write a document from a short brief and save it as a Word file.",
        "trigger": "manual",
        "steps": (
            _step_key("manual", "Start", {}, "Trigger"),
            _step_key("ai_generate", "Write the text",
                      {"prompt": "Write the document: {{brief}}", "save_as": "text"}),
            _step_key("doc_word", "Save the document",
                      {"action": "Create", "path": "drafts/{{title}}.docx",
                       "content": "{{text}}"}),
        ),
    },
)


def list_templates() -> list[dict]:
    """What the screen shows: no node data, one line each."""
    return [{"id": t["id"], "name": t["name"], "category": t["category"],
             "description": t["description"], "trigger": t["trigger"],
             "steps": len(t["steps"])} for t in TEMPLATES]


def get(template_id: str) -> dict:
    for template in TEMPLATES:
        if template["id"] == template_id:
            return copy.deepcopy(template)
    raise KeyError(template_id)


def build(template_id: str, name: str = "", *, agent_id: str = "", employee_id: str = "",
          agent: dict | None = None) -> dict:
    """A new workflow document from a template, with new node and edge ids."""
    template = get(template_id)
    flow = flows.new_flow(name.strip() or template["name"], agent_id=agent_id,
                          employee_id=employee_id, agent=agent,
                          trigger=template["trigger"])
    nodes, edges = _graph(template)
    flow["nodes"] = flows.with_connections(nodes, edges)
    flow["edges"] = edges
    flow["template"] = template_id
    return flows.validate(flow)


def _graph(template: dict) -> tuple[list[dict], list[dict]]:
    """Nodes left to right, and the edges that join them in order."""
    nodes, edges = [], []
    previous = None
    for index, step in enumerate(template["steps"]):
        node_id = f"n_{index + 1:02d}_{template['id'].replace('-', '_')}"
        key = step["key"]
        config = node_config.default_config(key)
        config.update(step.get("config") or {})
        nodes.append({"id": node_id, "type": key, "name": step["name"],
                      "subtitle": step.get("subtitle") or key,
                      "trigger": index == 0, "x": -430.0 + index * 220, "y": 0.0,
                      "config": config})
    links = template.get("links") or tuple((i, i + 1) for i in range(len(nodes) - 1))
    for source, target in links:
        edges.append({"id": f"e_{edges.__len__() + 1:02d}", "from": nodes[source]["id"],
                      "port": 0, "to": nodes[target]["id"]})
    return nodes, edges
