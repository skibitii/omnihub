import os

from mcp.server.mcpserver import MCPServer

app = MCPServer("echo")


@app.tool()
def shout(text: str) -> str:
    """Upper-case some text."""
    return text.upper() + os.environ.get("MARK", "")


app.run()
