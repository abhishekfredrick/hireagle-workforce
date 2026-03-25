import uuid
from django.db import models
from services.utils import generate_uuid


class Feedback(models.Model):
    """User feedback submissions."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    user = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name='feedback_items')
    message = models.TextField()
    page_url = models.CharField(max_length=500, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'feedback'
        ordering = ['-created_at']

    def __str__(self):
        return f'Feedback by {self.user_id} at {self.created_at}'
