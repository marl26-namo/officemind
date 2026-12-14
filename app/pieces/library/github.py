"""GitHub piece: open issues, comment and read them with a personal access token."""
from __future__ import annotations

from urllib.parse import quote

from ...automation.integrations.base import ActionError
from ..core import Action, ActionContext, Piece, Prop, Property, SecretTextAuth

API = "https://api.github.com"
VERSION = "2022-11-28"


class GitHubAuth(SecretTextAuth):
    def __init__(self):
        super().__init__("token", "Personal access token")


def _headers(ctx: ActionContext) -> dict:
    token = str(ctx.value("token") or "").strip()
    if not token:
        raise ActionError("Save the GitHub token in the connection.")
    return {"Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": VERSION}


def _repo_url(ctx: ActionContext, tail: str) -> str:
    owner = str(ctx.props.get("owner") or "").strip()
    repo = str(ctx.props.get("repo") or "").strip()
    if not owner or not repo:
        raise ActionError("Enter the owner and the repository name.")
    return f"{API}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}{tail}"


def _create_issue(ctx: ActionContext):
    title = str(ctx.props.get("title") or "").strip()
    if not title:
        raise ActionError("Write the issue title.")
    payload = {"title": title, "body": str(ctx.props.get("body") or "")}
    labels = [label.strip() for label in str(ctx.props.get("labels") or "").split(",")
              if label.strip()]
    if labels:
        payload["labels"] = labels
    answer = ctx.http.request("POST", _repo_url(ctx, "/issues"),
                              headers=_headers(ctx), json_body=payload)
    data = answer.data if isinstance(answer.data, dict) else {}
    return {"number": data.get("number"), "url": data.get("html_url", ""),
            "state": data.get("state", ""), "title": data.get("title", title)}


def _list_issues(ctx: ActionContext):
    state = str(ctx.props.get("state") or "open")
    limit = max(1, min(100, int(ctx.props.get("limit") or 20)))
    answer = ctx.http.request("GET", _repo_url(ctx, "/issues"),
                              headers=_headers(ctx),
                              params={"state": state, "per_page": limit})
    rows = answer.data if isinstance(answer.data, list) else []
    issues = [{"number": i.get("number"), "title": i.get("title", ""),
               "state": i.get("state", ""), "url": i.get("html_url", ""),
               "author": (i.get("user") or {}).get("login", "")}
              for i in rows if isinstance(i, dict) and "pull_request" not in i]
    return {"issues": issues, "count": len(issues)}


def _comment_issue(ctx: ActionContext):
    number = int(ctx.props.get("number") or 0)
    body = str(ctx.props.get("body") or "").strip()
    if number < 1:
        raise ActionError("Enter the issue number.")
    if not body:
        raise ActionError("Write the comment.")
    answer = ctx.http.request("POST", _repo_url(ctx, f"/issues/{number}/comments"),
                              headers=_headers(ctx), json_body={"body": body})
    data = answer.data if isinstance(answer.data, dict) else {}
    return {"id": data.get("id"), "url": data.get("html_url", ""), "issue": number}


class GitHubPiece(Piece):
    key = "github"
    name = "GitHub"
    description = "Create issues, comment and read issues in a repository."
    category = "Developer"
    color = "#24292f"
    glyph = "code"
    connection_type = "GitHub"
    auth = GitHubAuth()

    def actions(self) -> tuple:
        return (
            Action("create_issue", "Create issue",
                   "Open a new issue in a repository.",
                   (Prop("owner", "Owner", "text", True),
                    Prop("repo", "Repository", "text", True),
                    Prop("title", "Title", "text", True),
                    Property.LongText("Body", False),
                    Prop("labels", "Labels (comma separated)", "text")),
                   _create_issue, "issue", changes_data=True),
            Action("list_issues", "List issues",
                   "Read the issues of a repository.",
                   (Prop("owner", "Owner", "text", True),
                    Prop("repo", "Repository", "text", True),
                    Property.StaticDropdown("State", ("open", "closed", "all"), False,
                                            "open"),
                    Property.Number("Limit", False, "", 20)),
                   _list_issues, "issues"),
            Action("comment_issue", "Comment on an issue",
                   "Add a comment to one issue.",
                   (Prop("owner", "Owner", "text", True),
                    Prop("repo", "Repository", "text", True),
                    Property.Number("Number", True),
                    Property.LongText("Body", True)),
                   _comment_issue, "comment", changes_data=True),
        )


PIECES = (GitHubPiece(),)
