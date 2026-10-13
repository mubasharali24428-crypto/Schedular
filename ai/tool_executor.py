"""A4 S6 — AI tool execution engine.

Core system that executes AI tool calls, validates results, and creates proposals.
This is the missing piece that ties tool definitions to actual execution.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Dict, List, Optional

from ai.tools import TOOLS, validate_tool_call
from ai.providers import ProviderConfig, complete
from ai.proposal_manager import Proposal, ProposalStatus


class ToolExecutionError(Exception):
    pass
class ToolExecutor:
    """Executes AI tool calls and manages proposal workflow."""
    
    def __init__(self):
        self.execution_history: List[Dict] = []
        self._current_user_id: Optional[int] = None
    
    def execute_tool_call(self, tool_name: str, args: Dict, user_context: Dict) -> Dict:
        """Execute an AI tool call and return structured result."""
        start_time = time.time()
        self._current_user_id = user_context.get("user_id")
        
        try:
            # Step 1: Validate tool call
            validation = validate_tool_call(tool_name, args)
            if not validation["ok"]:
                return {
                    "success": False,
                    "tool": tool_name,
                    "errors": validation["problems"],
                    "execution_time": time.time() - start_time,
                }
            
            # Step 2: Get tool spec
            tool_spec = validation["tool"]
            
            # Step 3: Execute AI completion
            prompt = self._build_tool_prompt(tool_name, args, user_context)
            ai_response = self._call_ai_with_tools(prompt, tool_name, args, user_context)
            
            # Step 4: Parse and validate results
            parsed_result = self._parse_ai_response(ai_response, tool_spec)
            
            # Step 5: Create proposal
            proposal = self._create_proposal(
                tool_name, args, parsed_result, user_context
            )
            
            execution_time = time.time() - start_time
            result = {
                "success": True,
                "tool": tool_name,
                "args": args,
                "result": parsed_result,
                "proposal_id": proposal.id,
                "execution_time": execution_time,
                "timestamp": time.time(),
            }
            
            self._log_execution(tool_name, args, result, execution_time)
            return result
            
        except Exception:
            logging.getLogger(__name__).exception("tool %s failed", tool_name)
            return {
                "success": False,
                "tool": tool_name,
                "errors": ["Execution failed"],
                "execution_time": time.time() - start_time,
            }
    
    def _build_tool_prompt(self, tool_name: str, args: Dict, user_context: Dict) -> str:
        """Build AI prompt for tool execution."""
        tool_spec = TOOLS[tool_name]
        
        prompt_parts = [
            f"You are an AI scheduling assistant. Execute the {tool_name} tool.",
            f"Tool description: {tool_spec['summary']}",
            f"Tool arguments: {json.dumps(args, indent=2)}",
            f"User context: {json.dumps(user_context, indent=2)}",
            "",
            "IMPORTANT:",
            "1. Use only the arguments provided. Do not make up values.",
            "2. Follow the tool's expected output format exactly.",
            "3. Do not attempt to write, save, publish, or modify any data.",
            "4. Return valid JSON with the tool's expected result structure.",
            "",
            "Response must be valid JSON only:",
        ]
        
        return "\n".join(prompt_parts)
    
    def _call_ai_with_tools(self, prompt: str, tool_name: str, args: Dict, user_context: Dict) -> str:
        """Call AI with tool context and get response, using the requesting user's own key."""
        from scheduler.models import LLMCredential
        mine = LLMCredential.objects.filter(user_id=user_context.get("user_id"))
        cred = mine.filter(is_default=True).first() or mine.first()
        
        if not cred:
            raise ToolExecutionError("No LLM key configured for this user")
        
        # Create provider config
        provider_config = ProviderConfig(
            provider=cred.provider,
            model=cred.model,
            api_key=cred.get_api_key(),
            base_url=cred.base_url,
        )
        
        # Add system prompt about tool usage
        system_prompt = (
            "You are an AI scheduling assistant that executes specific tools. "
            "You must follow the tool's exact specification and return valid JSON. "
            f"The tool you are executing is '{tool_name}'. "
            "Do not deviate from the tool's expected output format."
        )
        
        try:
            response = complete(
                provider_config,
                system_prompt,
                prompt[:200_000],  # Limit prompt length
                reasoning=False,
            )
            return response.strip()
        except Exception as e:
            raise ToolExecutionError(f"AI completion failed: {str(e)}")
    
    def _parse_ai_response(self, ai_response: str, tool_spec: Dict) -> Dict:
        """Parse AI response and validate against tool specification."""
        try:
            # Try to parse as JSON
            parsed = json.loads(ai_response)
            
            # Validate against expected tool output structure
            if not isinstance(parsed, dict):
                raise ToolExecutionError("AI response must be a JSON object")
            
            # Add metadata
            parsed["_tool_name"] = tool_spec.get("name", "unknown")
            parsed["_parsed_at"] = time.time()
            
            return parsed
            
        except json.JSONDecodeError as e:
            raise ToolExecutionError(f"Invalid JSON response from AI: {str(e)}")
    
    def _create_proposal(self, tool_name: str, args: Dict, result: Dict, user_context: Dict) -> Proposal:
        """Create a proposal from tool execution result."""
        from ai.proposal_manager import ProposalManager
        
        proposal_data = {
            "tool_name": tool_name,
            "args": args,
            "result": result,
            "user_context": user_context,
            "status": ProposalStatus.PENDING_REVIEW,
        }
        
        return ProposalManager.create(proposal_data)
    
    def _log_execution(self, tool_name: str, args: Dict, result: Dict, execution_time: float):
        """Log execution for debugging and analytics."""
        log_entry = {
            "timestamp": time.time(),
            "tool": tool_name,
            "args": args,
            "success": result.get("success", False),
            "execution_time": execution_time,
        }
        self.execution_history.append(log_entry)

        if log_entry["success"]:
            print(f"✓ Tool executed: {tool_name} ({execution_time:.2f}s)")
        else:
            print(f"✗ Tool failed: {tool_name} - {log_entry.get('errors', ['Unknown error'])[0]}")

        self._persist_usage(tool_name, args, result, execution_time)

    def _persist_usage(self, tool_name: str, args: Dict, result: Dict, execution_time: float):
        """Persist tool usage to database for analytics."""
        try:
            from django.contrib.auth import get_user_model
            from scheduler.models import ToolUsageLog

            User = get_user_model()

            user_id = self._current_user_id
            if user_id:
                user = User.objects.filter(id=user_id).first()
            else:
                user = None

            ToolUsageLog.objects.create(
                tool_name=tool_name,
                user=user,
                success=result.get("success", False),
                execution_time_ms=int(execution_time * 1000),
                error_message=result.get("errors", [""])[0] if result.get("errors") else "",
                input_args={k: str(v) for k, v in args.items() if k not in ("password", "api_key", "token")},
                result_summary=str(result.get("result", ""))[:500],
            )
        except Exception:
            logging.getLogger(__name__).warning("tool usage row not saved", exc_info=True)
    
    def get_execution_history(self, limit: int = 100) -> List[Dict]:
        """Get recent execution history."""
        return self.execution_history[-limit:]
    
    def get_tool_status(self) -> Dict:
        """Get status of all tools."""
        from ai.tools import names
        
        return {
            "available_tools": names(),
            "execution_count": len(self.execution_history),
            "success_rate": self._calculate_success_rate(),
        }
    
    def _calculate_success_rate(self) -> float:
        """Calculate success rate of tool executions."""
        if not self.execution_history:
            return 0.0
        
        successful = sum(1 for entry in self.execution_history if entry["success"])
        return successful / len(self.execution_history)
# Global tool executor instance
_executor = ToolExecutor()


def execute_tool(tool_name: str, args: Dict, user_context: Dict) -> Dict:
    """Convenience function to execute a tool."""
    return _executor.execute_tool_call(tool_name, args, user_context)


def get_tool_status() -> Dict:
    """Get global tool execution status."""
    return _executor.get_tool_status()


def get_execution_history(limit: int = 100) -> List[Dict]:
    """Get global execution history."""
    return _executor.get_execution_history(limit)
