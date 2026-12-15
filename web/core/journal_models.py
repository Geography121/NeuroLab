"""本人思考和明确选择的继续位置，不记录自由浏览。"""
from django.db import models

from .research_models import ResearchQuestion


class ResearchFocus(models.Model):
    # 顺序号表示用户主动选择的先后，同一提交重发不会抢回继续位置。
    id = models.BigAutoField(primary_key=True)
    submission = models.UUIDField(unique=True)
    question = models.ForeignKey(ResearchQuestion, on_delete=models.PROTECT)
    selected_at = models.DateTimeField(auto_now_add=True)


class JournalEntry(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    question = models.ForeignKey(ResearchQuestion, related_name="journal", on_delete=models.PROTECT)
    thought = models.TextField(max_length=12000)
    next_step = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
