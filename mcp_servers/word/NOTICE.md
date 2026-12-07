# Word MCP Live (vendored)

`word_document_server/` is a copy of **word-mcp-live** v1.6.22
(https://github.com/ykarapazar/word-mcp-live, MIT licence, see
`LICENSE-word-mcp-live`), derived from GongRzhe/Office-Word-MCP-Server.

OfficeMind changes to the upstream code:

- `word_document_server/main.py`: every tool is registered through the
  OfficeMind permission / approval gate (`mcp_servers/common/gate`).
- `run_server()` no longer reads a non-existent `config['debug']` key on error.

Everything else is unchanged. Windows live editing needs Microsoft Word plus
`pywin32`; the file-based tools work on any platform.
