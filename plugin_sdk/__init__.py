"""Minimal SDK helpers for JSON-line OfficeMind plugins."""
from .protocol import PluginRequest, read_request, write_response

__all__ = ["PluginRequest", "read_request", "write_response"]
