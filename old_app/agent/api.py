"""Agent chat API endpoints."""
import json
import uuid
import traceback

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required

from services.agent_service import AgentService


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def chat(request):
    """Handle agent chat messages."""
    print("=== AGENT CHAT REQUEST RECEIVED ===")

    try:
        data = json.loads(request.body)
        print(f"Request data: {data}")

        message = data.get('message')
        session_id = data.get('session_id') or str(uuid.uuid4())

        if not message:
            return JsonResponse({'error': 'Message is required'}, status=400)

        # Stateless mode — no conversation persistence
        conversation_history = []

        agent = AgentService()
        result = agent.chat(message, conversation_history, user_id=str(request.user.id))
        print(f"Agent response received, tool calls: {len(result.get('tool_calls', []))}")

        # Simplify tool calls for response
        simplified_tool_calls = [{
            'name': tc['name'],
            'input': tc['input'],
        } for tc in result.get('tool_calls', [])]

        return JsonResponse({
            'status': 'success',
            'data': {
                'response': result['response'],
                'tool_calls': simplified_tool_calls,
                'session_id': session_id,
            }
        })

    except Exception as e:
        print(f"ERROR in chat endpoint: {str(e)}")
        traceback.print_exc()
        return JsonResponse({'error': str(e), 'details': traceback.format_exc()}, status=500)


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def reset_conversation(request):
    """Reset the conversation history for a session."""
    return JsonResponse({'status': 'success', 'message': 'Conversation reset'})
