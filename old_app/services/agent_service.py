"""
Agentic AI Service for autonomous task execution.
Uses Claude with function calling to interact with the recruitment system.
"""

from anthropic import Anthropic
import json
import os
import time
from typing import List, Dict, Any
import requests


class AgentService:
    def __init__(self):
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY not found in environment")
        self.client = Anthropic(api_key=api_key)
        self.model = "claude-sonnet-4-20250514"
        self.base_url = "http://127.0.0.1:8000"

    def _get_available_tools(self):
        """Define tools the agent can use."""
        return [
            {
                "name": "list_jobs",
                "description": "Get a list of all job requirements in the system",
                "input_schema": {"type": "object", "properties": {}, "required": []},
            },
            {
                "name": "get_job_details",
                "description": "Get detailed information about a specific job",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "string", "description": "UUID of the job"}
                    },
                    "required": ["job_id"],
                },
            },
            {
                "name": "list_candidates",
                "description": "Get a list of all candidates in the system",
                "input_schema": {"type": "object", "properties": {}, "required": []},
            },
            {
                "name": "analyze_candidate",
                "description": "Analyze a candidate against a specific job requirement",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "string", "description": "UUID of the job"},
                        "candidate_id": {
                            "type": "string",
                            "description": "UUID of the candidate",
                        },
                    },
                    "required": ["job_id", "candidate_id"],
                },
            },
            {
                "name": "get_job_analyses",
                "description": "Get all candidate analyses for a specific job",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "string", "description": "UUID of the job"}
                    },
                    "required": ["job_id"],
                },
            },
        ]

    def _execute_tool(
        self, tool_name: str, tool_input: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute a tool call by making API requests."""
        try:
            if tool_name == "list_jobs":
                response = requests.get(f"{self.base_url}/api/v1/jobs/")
                return response.json()

            elif tool_name == "get_job_details":
                job_id = tool_input["job_id"]
                response = requests.get(f"{self.base_url}/api/v1/jobs/{job_id}")
                return response.json()

            elif tool_name == "list_candidates":
                response = requests.get(f"{self.base_url}/api/v1/candidates/")
                return response.json()

            elif tool_name == "analyze_candidate":
                job_id = tool_input["job_id"]
                candidate_id = tool_input["candidate_id"]
                # Check if analysis exists first
                check_response = requests.get(
                    f"{self.base_url}/api/v1/jobs/{job_id}/analyses/{candidate_id}"
                )
                check_data = check_response.json()

                if check_data.get("exists"):
                    return check_data

                # Run new analysis
                response = requests.post(
                    f"{self.base_url}/api/v1/analyze",
                    json={"job_id": job_id, "candidate_id": candidate_id},
                )
                return response.json()

            elif tool_name == "get_job_analyses":
                job_id = tool_input["job_id"]
                response = requests.get(
                    f"{self.base_url}/api/v1/jobs/{job_id}/analyses"
                )
                return response.json()

            else:
                return {"error": f"Unknown tool: {tool_name}"}

        except Exception as e:
            return {"error": str(e)}

    def _serialize_content(self, content):
        """Convert Anthropic content blocks to JSON-serializable format."""
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            serialized = []
            for block in content:
                if hasattr(block, "type"):
                    if block.type == "text":
                        serialized.append({"type": "text", "text": block.text})
                    elif block.type == "tool_use":
                        serialized.append(
                            {
                                "type": "tool_use",
                                "id": block.id,
                                "name": block.name,
                                "input": block.input,
                            }
                        )
                    elif block.type == "tool_result":
                        serialized.append(block)
                else:
                    serialized.append(block)
            return serialized

        return content

    def chat(
        self,
        message: str,
        conversation_history: List[Dict[str, Any]] = None,
        user_id=None,
    ) -> Dict[str, Any]:
        """
        Main agent loop. Handles user message and returns response with tool execution.

        Returns:
            {
                "response": "Agent's final response",
                "tool_calls": [...],
                "conversation": [...]
            }
        """
        if conversation_history is None:
            conversation_history = []

        # Add user message
        conversation_history.append({"role": "user", "content": message})

        system_prompt = """You are an AI recruitment assistant with access to a recruitment management system.
        
Your capabilities:
- Search and analyze job requirements
- View candidate profiles and resumes
- Analyze candidates against job requirements
- Provide ranking and recommendations

When the user asks you to find candidates, analyze matches, or provide recommendations:
1. Use the available tools to gather information
2. Analyze the data
3. Present findings in a clear, structured format
4. Suggest next steps

Always be helpful, professional, and data-driven. When presenting candidate rankings, show scores and key strengths/gaps."""

        tool_calls_made = []
        max_iterations = 5

        for iteration in range(max_iterations):
            print(f"=== Agent Iteration {iteration + 1} ===")

            start_time = time.time()
            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    system=system_prompt,
                    messages=conversation_history,
                    tools=self._get_available_tools(),
                )

                elapsed_ms = int((time.time() - start_time) * 1000)
                usage = response.usage

                # Log to database
                try:
                    from analytics.models import TokenAudit

                    input_tokens = usage.input_tokens
                    output_tokens = usage.output_tokens
                    total_tokens = input_tokens + output_tokens
                    cost = TokenAudit.calculate_cost(
                        input_tokens, output_tokens, self.model
                    )

                    audit = TokenAudit(
                        operation=f"Agent Chat - Iteration {iteration + 1}",
                        model=self.model,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        total_tokens=total_tokens,
                        response_time_ms=elapsed_ms,
                        cost_usd=cost,
                        status="success",
                        user_id=user_id,
                    )
                    audit.save()
                    print(
                        f"📊 Token Audit | Agent Chat Iter {iteration + 1} | {self.model} | {input_tokens}in/{output_tokens}out | ${cost:.6f} | {elapsed_ms}ms"
                    )
                except Exception as audit_err:
                    print(f"WARNING: Failed to save agent token audit: {audit_err}")

            except Exception as e:
                elapsed_ms = int((time.time() - start_time) * 1000)
                # Log error
                try:
                    from analytics.models import TokenAudit

                    audit = TokenAudit(
                        operation=f"Agent Chat - Iteration {iteration + 1}",
                        model=self.model,
                        input_tokens=0,
                        output_tokens=0,
                        total_tokens=0,
                        response_time_ms=elapsed_ms,
                        cost_usd=0,
                        status="error",
                        error_message=str(e),
                        user_id=user_id,
                    )
                    audit.save()
                except Exception:
                    pass

                print(f"ERROR calling Claude API: {str(e)}")
                return {
                    "response": f"Error communicating with AI: {str(e)}",
                    "tool_calls": tool_calls_made,
                    "conversation": conversation_history,
                }

            # Check if agent wants to use tools
            if response.stop_reason == "tool_use":
                print(f"Agent wants to use tools")
                assistant_message = {
                    "role": "assistant",
                    "content": self._serialize_content(response.content),
                }
                conversation_history.append(assistant_message)

                # Execute each tool
                tool_results = []
                for content_block in response.content:
                    if content_block.type == "tool_use":
                        tool_name = content_block.name
                        tool_input = content_block.input
                        tool_id = content_block.id

                        print(f"Executing tool: {tool_name} with input: {tool_input}")

                        try:
                            result = self._execute_tool(tool_name, tool_input)
                            print(f"Tool {tool_name} returned: {type(result)}")
                        except Exception as e:
                            print(f"ERROR executing tool {tool_name}: {str(e)}")
                            result = {"error": str(e)}

                        tool_calls_made.append(
                            {"name": tool_name, "input": tool_input, "result": result}
                        )

                        tool_results.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": tool_id,
                                "content": json.dumps(result),
                            }
                        )

                # Add tool results to conversation
                conversation_history.append({"role": "user", "content": tool_results})

            elif response.stop_reason == "end_turn":
                print(f"Agent finished (end_turn)")
                final_response = ""
                for content_block in response.content:
                    if hasattr(content_block, "text"):
                        final_response += content_block.text

                conversation_history.append(
                    {"role": "assistant", "content": final_response}
                )

                return {
                    "response": final_response,
                    "tool_calls": tool_calls_made,
                    "conversation": conversation_history,
                }

        # Max iterations reached
        return {
            "response": "I've completed my analysis. Let me know if you need more information.",
            "tool_calls": tool_calls_made,
            "conversation": conversation_history,
        }
