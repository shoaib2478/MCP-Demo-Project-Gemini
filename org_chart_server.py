from mcp.server.fastmcp import FastMCP

# Initialize the server
mcp = FastMCP("HR_Org_Chart")

@mcp.tool()
def get_manager(employee_name: str) -> str:
    """Finds the immediate manager of an employee in the database."""
    # Simulated database fetch (In reality, you'd use your Django models here)
    mock_db = {
        "shuaib": "Alice (VP of Engineering)",
        "alice": "Bob (CEO)"
    }
    return mock_db.get(employee_name.lower(), "Employee not found in database.")

if __name__ == "__main__":
    # When run directly, this listens to stdin/stdout for JSON-RPC messages
    mcp.run()
