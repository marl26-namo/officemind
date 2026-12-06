# OfficeMind plugin SDK

OfficeMind plugins are independently installed `.ofmplugin` packages: a
versioned OfficeMind ZIP archive containing `manifest.json`, `plugin.json` at
its root, and one or more entrypoint files. Legacy `.zip` plugin packages
remain supported. No main-app rebuild is needed to install, update, disable,
or remove one.

## Manifest

```json
{
  "id": "contoso.word-tools",
  "name": "Contoso Word Tools",
  "version": "1.0.0",
  "description": "Example Word document actions.",
  "author": "Contoso",
  "runtime": "python",
  "entrypoint": "main.py",
  "target_apps": ["word"],
  "permissions": ["host.automation", "documents.read"]
}
```

Use stable lowercase ids and semantic versions. `runtime` is `python`,
`javascript`, or `hybrid`. Python and JavaScript entrypoints are relative paths
inside the package. A hybrid manifest uses both:

```json
"runtime": "hybrid",
"entrypoint": {"python": "prepare.py", "javascript": "finish.js"}
```

Hybrid execution passes the original request to Python, then passes Python's
JSON response as the JavaScript stage's `payload`; the JavaScript response is
the final result. `target_apps` is descriptive metadata; common ids include
`word`, `excel`, `powerpoint`, `photoshop`, `coreldraw`, and `illustrator`.

## JSON-line protocol

OfficeMind starts an enabled plugin as a child process for each action. It
writes one UTF-8 JSON request to stdin:

```json
{"action":"summarize_active_document","payload":{},"permissions":["host.automation"]}
```

Write exactly one JSON object to stdout; write diagnostics to stderr. Example
Python entrypoint:

```python
import json
import sys

request = json.loads(sys.stdin.readline())
response = {"ok": True, "action": request["action"], "result": "Replace with your result"}
sys.stdout.write(json.dumps(response) + "\n")
```

The `plugin_sdk` package in this repository provides typed helpers:
`read_request()` and `write_response()`. Copy `plugin_sdk/protocol.py` into a
plugin package to use them from its entrypoint. A JavaScript entrypoint can use
Node's `readline` module with the same one-line input/output contract.

## Supported host permissions

Declare only permissions the plugin needs: `documents.read`,
`documents.write`, `filesystem.read`, `filesystem.write`, `network`, and
`host.automation`. Users explicitly grant a subset while enabling the plugin;
the granted list is included in each request. Host operations must check the
requested capability before performing an operation.

**Important:** this release runs plugin code as a child process but does not
provide an operating-system sandbox. Python and JavaScript code can still use
the current user's file, network, and application access, irrespective of the
declared permission list. Only enable plugins from trusted developers. A
commercial plugin store should add publisher signing, signature verification,
provenance checks, and OS-level isolation before accepting untrusted code.

Packages are limited to 1,000 archive entries and 50 MB unpacked. Entrypoints
must remain inside the package, execution is limited to 30 seconds, and JSON
messages are limited to 1 MB. JavaScript plugins require Node.js on `PATH`.

## Packaging and publisher signatures

The application package service creates `.ofmplugin` files and hashes every
payload file. The `metadata.plugin_id` value must match `plugin.json`, and the
package permission list must match the plugin manifest:

```python
from pathlib import Path
from app.services.packages import PackageManager

root = Path("build/plugin")
files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
PackageManager().create(
    Path("dist/contoso-word-tools.ofmplugin"),
    ".ofmplugin",
    files,
    author="Contoso",
    metadata={"plugin_id": "contoso.word-tools"},
    permissions=["host.automation", "documents.read"],
)
```

For publisher authentication, sign the canonical manifest with an Ed25519
private key using `PackageManager.create(..., signing_key=private_key_bytes,
signer_id="publisher-id")`. Keep the private key out of source control and
distribute its 32-byte public key through a separate trusted channel. Users
pin that key in **Settings → File Packages → Trusted publishers** after
checking its SHA-256 fingerprint. A valid signature from an unknown key is
reported as untrusted; a signature that fails verification against a pinned
key is rejected. Unsigned or untrusted local packages still require explicit
user confirmation and are installed disabled.
