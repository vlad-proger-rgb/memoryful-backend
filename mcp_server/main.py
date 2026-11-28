from fastmcp import FastMCP

from .settings import MCP_HOST, MCP_PORT, MCP_TRANSPORT
from .tools import (
    ai_usage,
    days,
    insights,
    months,
    tags,
    trackables,
    week_digests,
    workspaces,
)

mcp = FastMCP(name="Memoryful MCP Server")

# days tools
mcp.tool()(days.get_days)
mcp.tool()(days.get_day_by_timestamp)
mcp.tool()(days.get_random_day)

# months tools
mcp.tool()(months.get_months_by_year)
mcp.tool()(months.get_month_by_year_and_month_number)

# insights tools
mcp.tool()(insights.get_insights)

# tags tools
mcp.tool()(tags.get_tags)
mcp.tool()(tags.get_tag_by_id)

# trackables tools
mcp.tool()(trackables.get_trackables)
mcp.tool()(trackables.get_trackable_by_id)
mcp.tool()(trackables.get_trackable_types)
mcp.tool()(trackables.get_trackable_type_by_id)

# week digest tools
mcp.tool()(week_digests.get_week_digests)
mcp.tool()(week_digests.get_week_digest)

# workspaces tools
mcp.tool()(workspaces.get_my_workspace)

# AI usage tools
mcp.tool()(ai_usage.get_my_ai_usage)

if __name__ == "__main__":
    # stdio for a desktop client that launches the server directly; streamable-HTTP otherwise.
    if MCP_TRANSPORT == "stdio":
        mcp.run()
    else:
        mcp.run(transport="http", host=MCP_HOST, port=MCP_PORT)
