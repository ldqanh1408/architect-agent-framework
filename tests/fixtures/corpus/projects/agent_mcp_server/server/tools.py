"""MCP tool definitions: lookup_ticket and search_knowledge_base."""

from mcp.server import Server

server = Server("support-tools")


@server.tool()
def lookup_ticket(ticket_id: str) -> dict:
    return {"id": ticket_id}
