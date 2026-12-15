"""仅记录明确归属的页面操作。"""
from django.db import models

from .research_models import ResearchQuestion


class ResearchActivity(models.Model):
    question = models.ForeignKey(ResearchQuestion, on_delete=models.PROTECT, related_name="activities")
    visit = models.UUIDField()
    kind = models.CharField(max_length=24)
    object_key = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["question", "visit"], name="one_activity_per_visit")
        ]
