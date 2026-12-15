"""Django Admin 配置（A2 主题与资源；A3 只读笔记索引；A5 只读 Zotero 缓存）。"""

from django.contrib import admin, messages
from django.db.models import Count

from . import notes
from .models import NoteIndex, Resource, Topic, ZoteroCacheState, ZoteroItem


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "parent", "resource_count", "updated_at")
    list_filter = ("parent",)
    search_fields = ("name", "slug", "description")
    autocomplete_fields = ("parent",)
    list_select_related = ("parent",)
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        ("基本信息", {"fields": ("name", "slug", "description")}),
        ("层级关系", {"fields": ("parent",)}),
        ("记录", {"fields": ("created_at", "updated_at")}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(resource_total=Count("resources"))

    @admin.display(description="资源数", ordering="resource_total")
    def resource_count(self, obj):
        return obj.resource_total


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "type",
        "topic",
        "parent_resource",
        "status",
        "updated_at",
    )
    list_filter = ("type", "status", "topic")
    search_fields = ("title", "url", "source_key")
    autocomplete_fields = ("topic", "parent_resource")
    list_select_related = ("topic", "parent_resource")
    readonly_fields = ("updated_at",)
    list_per_page = 30
    ordering = ("type", "title")
    fieldsets = (
        ("基本信息", {"fields": ("type", "title", "url")}),
        ("分类与归属", {"fields": ("topic", "parent_resource")}),
        ("学习状态", {"fields": ("status", "source_key")}),
        ("记录", {"fields": ("updated_at",)}),
    )


@admin.register(NoteIndex)
class NoteIndexAdmin(admin.ModelAdmin):
    """笔记索引只读：正文与元数据都来自 vault/notes 下的 Markdown 文件。

    这里不提供新增与删除，避免把索引误当成笔记本体；需要刷新时使用
    「重建笔记索引」动作，或运行 ``manage.py reindex_notes``。
    """

    list_display = (
        "title",
        "relative_path",
        "kind",
        "provenance",
        "updated_at",
        "indexed_at",
    )
    list_filter = ("kind", "provenance", "topics")
    search_fields = ("title", "note_id", "relative_path")
    filter_horizontal = ("topics",)
    readonly_fields = (
        "note_id",
        "relative_path",
        "title",
        "topics",
        "kind",
        "provenance",
        "updated_at",
        "indexed_at",
    )
    list_per_page = 30
    actions = ("rebuild_index_action",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="按 vault/notes 重建笔记索引")
    def rebuild_index_action(self, request, queryset):
        report = notes.rebuild_index()
        level = messages.SUCCESS if not report.warnings else messages.WARNING
        self.message_user(request, f"索引重建完成：{report.summary()}", level=level)
        for warning in report.warnings[:20]:
            self.message_user(request, warning, level=messages.WARNING)


@admin.register(ZoteroItem)
class ZoteroItemAdmin(admin.ModelAdmin):
    """Zotero 缓存只读：内容来自 Zotero，网站不在这里编辑文献。"""

    list_display = ("title", "item_type", "creators", "year", "doi", "synced_at")
    list_filter = ("item_type",)
    search_fields = ("title", "item_key", "creators", "doi")
    readonly_fields = (
        "item_key",
        "item_type",
        "title",
        "creators",
        "year",
        "doi",
        "url",
        "synced_at",
    )
    list_per_page = 50
    ordering = ("-year", "title", "item_key")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ZoteroCacheState)
class ZoteroCacheStateAdmin(admin.ModelAdmin):
    """缓存归属状态只读，由同步命令或页面按钮写入。"""

    list_display = ("server_id", "api_version", "synced_at", "updated_at")
    readonly_fields = ("server_id", "api_version", "synced_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

