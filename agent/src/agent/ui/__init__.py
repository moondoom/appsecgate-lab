"""Operator Web UI for AppSecGate Lab (NiceGUI).

Thin read/operations layer over the existing agent modules and ClickHouse.
The browser talks only to this backend; ClickHouse and LiteLLM are reached
server-side only.
"""
