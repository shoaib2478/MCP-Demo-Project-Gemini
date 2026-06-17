import asyncio
from google import genai
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
# import time

async def run_agent():
    # 1. Initialize the official Google GenAI SDK
    ai_client = genai.Client() 
    
    # 2. Configure the stdio transport (Booting the subprocess)
    server_params = StdioServerParameters(
        command="python",
        args=["org_chart_server.py"]
    )
    
    print("[1] Booting MCP Server Subprocess...")
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            # 3. The Handshake: Client asks Server what it can do
            await session.initialize()
            mcp_tools = await session.list_tools()
            print(f"[2] Server handshake complete. Exposed tools: {[t.name for t in mcp_tools.tools]}")
            # time.sleep(90)            
            # --- We translate the MCP tool into a Gemini Tool Schema ---
            gemini_tool = types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name="get_manager",
                        description="Finds the immediate manager of an employee.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={"employee_name": types.Schema(type=types.Type.STRING)},
                            required=["employee_name"]
                        )
                    )
                ]
            )
            
            # 4. Trigger Gemini
            prompt = "Who is the manager for Shuaib? Keep your answer brief."
            print(f"\n[3] Sending Prompt to Gemini: '{prompt}'")
            
            response = ai_client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(tools=[gemini_tool])
            )
            
            # 5. Intercept the Tool Call
            if response.function_calls:
                call = response.function_calls[0]
                print(f"[4] Gemini reasoning paused. It requested tool execution: {call.name}({call.args})")
                
                # 6. Execute the tool locally via MCP
                mcp_result = await session.call_tool(call.name, call.args)
                text_result = mcp_result.content[0].text
                print(f"[5] MCP Server returned data: {text_result}")
                
                # 7. (Optional) Hand the data back to Gemini to finish the response
                # This completes the ReAct (Reason, Act, Observe) loop!
                
            print("\n[6] Task Complete. Tearing down subprocess.")
                
if __name__ == "__main__":
    asyncio.run(run_agent())
