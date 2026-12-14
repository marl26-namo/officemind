"""Notion piece: create pages, query a database and search the workspace.

Every request carries the integration token and the Notion API version. A page
under a page keeps its title in ``properties.title``; a page under a database
needs the database's own property names, so that action takes a JSON object of
properties and checks it before it is sent.
"""
from __future__ import annotations

import json

from ...automation.integrations.base import ActionError
from ..core import Action, ActionContext, Piece, Prop, Property, SecretTextAuth

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"


class NotionAuth(SecretTextAuth):
    def __init__(self):
        super().__init__("token", "Integration token")


def _headers(ctx: ActionContext) -> dict:
    token = str(ctx.value("token") or "").strip()
    if not token:
        raise ActionError("Save the Notion integration token in the connection.")
    return {"Authorization": f"Bearer {token}", "Notion-Version": VERSION}


def _json_prop(ctx: ActionContext, key: str) -> dict:
    raw = ctx.props.get(key)
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        raise ActionError(f"{key} is not valid JSON.") from None
    if not isinstance(value, dict):
        raise ActionError(f"{key} must be a JSON object.")
    return value


def _title_properties(title: str) -> dict:
    return {"title": {"title": [{"type": "text", "text": {"content": title}}]}}


def _create_page(ctx: ActionContext):
    parent_id = str(ctx.props.get("parent_id") or "").strip()
    if not parent_id:
        raise ActionError("Enter the parent page or database ID.")
    parent_type = str(ctx.props.get("parent") or "Page")
    title = str(ctx.props.get("title") or "").strip()
    properties = _json_prop(ctx, "properties")
    if not properties:
        if parent_type == "Database":
            raise ActionError("Give the properties of the database page as JSON.")
        if not title:
            raise ActionError("Write the page title.")
        properties = _title_properties(title)
    payload = {"parent": {("database_id" if parent_type == "Database" else "page_id"):
                          parent_id},
               "properties": properties}
    answer = ctx.http.request("POST", f"{API}/pages", headers=_headers(ctx),
                              json_body=payload)
    data = answer.data if isinstance(answer.data, dict) else {}
    return {"id": data.get("id", ""), "url": data.get("url", ""),
            "parent": parent_type.lower()}


def _query_database(ctx: ActionContext):
    database_id = str(ctx.props.get("database_id") or "").strip()
    if not database_id:
        raise ActionError("Enter the database ID.")
    size = max(1, min(100, int(ctx.props.get("page_size") or 20)))
    payload: dict = {"page_size": size}
    filter_json = _json_prop(ctx, "filter")
    if filter_json:
        payload["filter"] = filter_json
    answer = ctx.http.request("POST", f"{API}/databases/{database_id}/query",
                              headers=_headers(ctx), json_body=payload)
    data = answer.data if isinstance(answer.data, dict) else {}
    pages = [{"id": p.get("id", ""), "url": p.get("url", ""),
              "created": p.get("created_time", "")}
             for p in data.get("results") or [] if isinstance(p, dict)]
    return {"pages": pages, "count": len(pages), "has_more": bool(data.get("has_more"))}


def _search(ctx: ActionContext):
    query = str(ctx.props.get("query") or "").strip()
    payload: dict = {"page_size": max(1, min(100, int(ctx.props.get("limit") or 20)))}
    if query:
        payload["query"] = query
    kind = str(ctx.props.get("kind") or "Any")
    if kind in ("Page", "Database"):
        payload["filter"] = {"value": kind.lower(), "property": "object"}
    answer = ctx.http.request("POST", f"{API}/search", headers=_headers(ctx),
                              json_body=payload)
    data = answer.data if isinstance(answer.data, dict) else {}
    results = [{"id": r.get("id", ""), "type": r.get("object", ""),
                "url": r.get("url", "")}
               for r in data.get("results") or [] if isinstance(r, dict)]
    return {"results": results, "count": len(results)}


class NotionPiece(Piece):
    key = "notion"
    name = "Notion"
    description = "Create pages, query databases and search a Notion workspace."
    category = "Documents"
    color = "#111111"
    glyph = "note"
    connection_type = "Notion"
    auth = NotionAuth()

    def actions(self) -> tuple:
        return (
            Action("create_page", "Create page",
                   "Create a page under a page or in a database.",
                   (Property.StaticDropdown("Parent", ("Page", "Database"), False,
                                            "Page"),
                    Prop("parent_id", "Parent ID", "text", True,
                         description="The page or database ID, from its link."),
                    Prop("title", "Title", "text"),
                    Property.Json("Properties", False, "{}")),
                   _create_page, "page", changes_data=True),
            Action("query_database", "Query database",
                   "Read the pages of a database, with an optional filter.",
                   (Prop("database_id", "Database ID", "text", True),
                    Property.Json("Filter", False, "{}"),
                    Property.Number("Page size", False, "", 20)),
                   _query_database, "pages"),
            Action("search", "Search",
                   "Search the pages and databases the integration can see.",
                   (Prop("query", "Search text", "text"),
                    Property.StaticDropdown("Kind", ("Any", "Page", "Database"), False,
                                            "Any"),
                    Property.Number("Limit", False, "", 20)),
                   _search, "results"),
        )


PIECES = (NotionPiece(),)
