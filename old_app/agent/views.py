from django.shortcuts import render
from django.contrib.auth.decorators import login_required


@login_required
def agent_chat(request):
    return render(request, 'agent/agent_chat.html')
