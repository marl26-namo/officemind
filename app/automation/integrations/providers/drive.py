"""Google Drive: upload, download and search files."""
from __future__ import annotations

import json
import uuid
from urllib.parse import quote

from ..base import ActionError, ActionSpec, InputField
from .google import GoogleIntegration

_UPLOAD = (
    InputField("name", "File name", required=True, default="note.txt"),
    InputField("content", "File content", "textarea", required=True,
               help="Text content. For other files, use a Code step to make the text first."),
    InputField("mime_type", "File type", default="text/plain"),
    InputField("folder_id", "Folder ID (optional)"),
)
_DOWNLOAD = (InputField("file_id", "File ID", required=True),)
_SEARCH = (
    InputField("query", "Search text", default="",
               help="For example name contains 'report'. Empty lists recent files."),
    InputField("limit", "How many files", "number", default=10),
)


class GoogleDriveIntegration(GoogleIntegration):
    key = "google_drive"
    name = "Google Drive"
    description = "Upload, download and search files in Google Drive."
    category = "Files"
    connection_type = "Google Drive"
    color = "#fbbc04"
    glyph = "folder"

    def actions(self) -> tuple:
        return (
            ActionSpec("upload", "Upload file", "Create a file from text.", _UPLOAD, "file",
                       changes_data=True),
            ActionSpec("download", "Download file", "Read the text of a file.", _DOWNLOAD, "file"),
            ActionSpec("search", "Search files", "Find files by name or type.", _SEARCH, "files"),
        )

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        if action == "upload":
            name = str(inputs.get("name") or "").strip()
            if not name:
                raise ActionError("Enter the file name.")
            metadata = {"name": name,
                        "mimeType": inputs.get("mime_type") or "text/plain"}
            if inputs.get("folder_id"):
                metadata["parents"] = [inputs["folder_id"]]
            boundary = "om" + uuid.uuid4().hex
            content = str(inputs.get("content") or "")
            body = (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(metadata)}\r\n"
                f"--{boundary}\r\nContent-Type: {metadata['mimeType']}\r\n\r\n"
                f"{content}\r\n--{boundary}--"
            )
            answer = self.call(
                http, "POST", "", token,
                absolute="https://www.googleapis.com/upload/drive/v3/files",
                params={"uploadType": "multipart", "fields": "id,name,mimeType,webViewLink"},
                data=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"})
            return _file(answer.data or {})
        if action == "download":
            file_id = str(inputs.get("file_id") or "").strip()
            if not file_id:
                raise ActionError("Enter the file ID.")
            answer = self.call(http, "GET", f"/drive/v3/files/{quote(file_id, safe='')}", token,
                               params={"alt": "media", "supportsAllDrives": "true"})
            data = answer.data
            if isinstance(data, (dict, list)):
                text = json.dumps(data)
            else:
                text = str(data or "")
            return {"file_id": file_id, "content": text, "content_type": "text"}
        limit = max(1, min(100, int(inputs.get("limit") or 10)))
        query = str(inputs.get("query") or "").strip()
        if query and "=" not in query and " contains " not in query:
            query = f"name contains '{query}'"
        params = {"pageSize": limit,
                  "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
                  "q": query or "trashed=false"}
        answer = self.call(http, "GET", "/drive/v3/files", token, params=params)
        files = [_file(item) for item in ((answer.data or {}).get("files") or [])]
        return {"files": files, "count": len(files)}


def _file(raw: dict) -> dict:
    return {"id": raw.get("id", ""), "name": raw.get("name", ""),
            "mime_type": raw.get("mimeType", ""),
            "modified": raw.get("modifiedTime", ""), "link": raw.get("webViewLink", "")}


INTEGRATIONS = (GoogleDriveIntegration(),)
