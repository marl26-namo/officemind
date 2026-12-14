"""The integration development kit (SDK).

A developer adds a folder with ``manifest.json`` and ``plugin.py``.

```python
from app.automation.sdk import PluginCatalog, scaffold

scaffold("integrations/plugins/acme_crm", "acme_crm", "Acme CRM")
catalog = PluginCatalog().discover("integrations/plugins")
print(catalog.actions())
print(catalog.run("acme_crm.ping", {"message": "hello"}))
```

Command line::

    python -m app.automation.sdk check integrations/plugins/acme_crm
    python -m app.automation.sdk new integrations/plugins/acme_crm acme_crm "Acme CRM"

Plain Python, no Qt.
"""
from __future__ import annotations

from .loader import Plugin, PluginCatalog, PluginError, load_plugin
from .manifest import new_manifest, normalize_manifest, validate_manifest
from .scaffold import scaffold

__all__ = ["Plugin", "PluginCatalog", "PluginError", "load_plugin", "new_manifest",
           "normalize_manifest", "validate_manifest", "scaffold"]
