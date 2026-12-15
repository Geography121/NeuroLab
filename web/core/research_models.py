"""个人研究树不依赖科学分类，来源只保存创建时的快照。"""
import uuid
from django.core.exceptions import ValidationError
from django.db import models, transaction


class ResearchQuestion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=300)
    parent = models.ForeignKey("self", null=True, blank=True, related_name="children",
                               on_delete=models.PROTECT)
    source = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(parent=models.F("id")),
                                   name="research_not_own_parent"),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        self.title = (self.title or "").strip()
        if not self.title:
            raise ValidationError({"title": "请写下你的疑问。"})
        seen = {self.pk}
        node = self.parent_id
        while node:
            if node in seen:
                raise ValidationError({"parent": "不能把问题放在自己或自己的分支下。"})
            seen.add(node)
            try:
                node = type(self).objects.values_list("parent_id", flat=True).get(pk=node)
            except type(self).DoesNotExist:
                raise ValidationError({"parent": "上级问题不存在。"}) from None

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
