"""按 vault/notes 重建笔记索引（A3）。

用法：
    python web\\manage.py reindex_notes            # 实际重建
    python web\\manage.py reindex_notes --dry-run   # 只看会有什么变化

该命令只读取 Markdown 文件，只写 NoteIndex 表，绝不修改笔记原文。
"""

from django.core.management.base import BaseCommand

from core import notes


class Command(BaseCommand):
    help = "扫描 vault/notes 下的 Markdown 文件并重建笔记索引（不修改笔记原文）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="只报告将要发生的改动，不写入数据库",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        report = notes.rebuild_index(dry_run=dry_run)
        prefix = "[试运行] " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(f"{prefix}索引重建完成：{report.summary()}")
        )
        if dry_run:
            self.stdout.write("未写入数据库；去掉 --dry-run 才会真正保存。")
        for warning in report.warnings:
            self.stderr.write(self.style.WARNING(warning))
