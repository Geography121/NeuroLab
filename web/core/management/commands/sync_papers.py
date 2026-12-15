"""从 Zotero Local API 刷新文献缓存（A5）。

用法：
    python web\\manage.py sync_papers

该命令只向本机 Zotero 发 GET，读取基础元数据后整体替换 NeuroLab 的
可重建缓存；不会修改 Zotero 中的任何条目、附件或批注。
"""

from django.core.management.base import BaseCommand, CommandError

from core import zotero


class Command(BaseCommand):
    help = "从本机 Zotero Local API 只读同步文献缓存（不修改 Zotero）"

    def handle(self, *args, **options):
        try:
            report = zotero.sync_cache()
        except zotero.ZoteroError as exc:
            raise CommandError(f"同步失败：{exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Zotero 缓存同步完成：{report.summary()}。"))
