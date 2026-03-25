"""
accounts app — views for WorkForce Intelligence Platform.
Login, logout, and registration.
"""
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from accounts.models_wf import User


def login_view(request):
    if request.user.is_authenticated:
        return redirect('workforce:dashboard')

    error = None
    if request.method == 'POST':
        email    = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        user     = authenticate(request, username=email, password=password)
        if user:
            login(request, user)
            return redirect(request.GET.get('next', 'workforce:dashboard'))
        error = 'Invalid email or password.'

    return render(request, 'accounts/login.html', {'error': error})


def logout_view(request):
    logout(request)
    return redirect('accounts:login')
