"""隔离实验的归属引用，不复制或改写实验原件。"""
from django.db import models

from .research_models import ResearchQuestion


class ExperimentLink(models.Model):
    kind = models.CharField(max_length=5, choices=(("run", "单次运行"), ("sweep", "参数扫描")))
    record_id = models.CharField(max_length=32)
    question = models.ForeignKey(ResearchQuestion, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="experiment_links")
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "record_id"], name="unique_experiment_link")]
        ordering = ["-updated_at", "-pk"]
