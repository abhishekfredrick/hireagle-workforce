from django.shortcuts import render
from django.contrib.auth.decorators import login_required


@login_required
def bulk_jobs_list(request):
    return render(request, 'bulk_ops/bulk_jobs_list.html')


@login_required
def bulk_job_detail(request, bulk_job_id):
    return render(request, 'bulk_ops/bulk_job_detail.html', {'bulk_job_id': bulk_job_id})
