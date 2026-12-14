"""Google Sheets: read, append and update rows."""
from __future__ import annotations

import re
from urllib.parse import quote

from ..base import ActionError, ActionSpec, InputField
from .google import GoogleIntegration

_ID = re.compile(r"/spreadsheets/d/([A-Za-z0-9-_]+)")
_RANGE = InputField("range", "Sheet and range", required=True, default="Sheet1!A1:D100",
                    help="For example Sheet1!A1:D20.")
_VALUES = InputField("values", "Rows (JSON list)", "json", required=True,
                     default='[["Ada", 10]]',
                     help="A list of rows: [[\"Ada\", 10], [\"Bob\", 20]].")


def spreadsheet_id(credentials: dict, inputs: dict) -> str:
    """The spreadsheet ID from the action, or from the saved connection link."""
    direct = str(inputs.get("spreadsheet_id") or "").strip()
    if direct:
        found = _ID.search(direct)
        return found.group(1) if found else direct
    link = str(credentials.get("url") or "").strip()
    found = _ID.search(link)
    if found:
        return found.group(1)
    if link and "://" not in link and "/" not in link:
        return link
    raise ActionError("Choose a Google Sheets connection with a spreadsheet link, or "
                      "enter the spreadsheet ID in the step.")


class GoogleSheetsIntegration(GoogleIntegration):
    key = "google_sheets"
    name = "Google Sheets"
    description = "Read, append and update rows of a Google Sheet."
    category = "Spreadsheets"
    connection_type = "Google Sheets"
    color = "#0f9d58"
    glyph = "table"

    def actions(self) -> tuple:
        return (
            ActionSpec("read", "Read rows", "Read the values of one range.",
                       (_RANGE,), "rows"),
            ActionSpec("append", "Append rows", "Add rows at the end of the sheet.",
                       (_RANGE, _VALUES), "result", changes_data=True),
            ActionSpec("update", "Update rows", "Write values into one range.",
                       (_RANGE, _VALUES), "result", changes_data=True),
        )

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        sheet = spreadsheet_id(context, inputs)
        cells = quote(str(inputs.get("range") or "Sheet1"), safe="")
        base = f"/v4/spreadsheets/{sheet}"
        if action == "read":
            answer = self.call(http, "GET", f"{base}/values/{cells}", token)
            data = answer.data or {}
            return {"spreadsheet_id": sheet, "range": data.get("range", inputs.get("range")),
                    "values": data.get("values") or []}
        values = inputs.get("values")
        if isinstance(values, str):
            raise ActionError("The rows must be a JSON list, for example [[\"Ada\", 10]].")
        if not isinstance(values, list) or not values:
            raise ActionError("Give at least one row to write.")
        rows = values if isinstance(values[0], list) else [values]
        if action == "append":
            answer = self.call(
                http, "POST", f"{base}/values/{cells}:append", token,
                params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
                json_body={"values": rows})
        else:
            answer = self.call(
                http, "PUT", f"{base}/values/{cells}", token,
                params={"valueInputOption": "USER_ENTERED"}, json_body={"values": rows})
        data = answer.data or {}
        return {"spreadsheet_id": sheet, "updated_range": data.get("updatedRange", ""),
                "updated_rows": data.get("updatedRows", len(rows)),
                "updated_cells": data.get("updatedCells", 0)}


INTEGRATIONS = (GoogleSheetsIntegration(),)
