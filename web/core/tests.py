"""NeuroLab 测试：A1 首页与本地限定；A2 主题/资源；A3 笔记索引与搜索；A4 备份与恢复；A5 Zotero 只读缓存；A6 实验运行记录浏览。"""

import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib import admin as django_admin
from django.contrib.auth import get_user_model
from django.core.exceptions import DisallowedHost, ValidationError
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import lab_runs, notes, zotero
from .models import NoteIndex, Resource, Topic, ZoteroCacheState, ZoteroItem

# scripts\ 不在 Django 的导入路径里，测试通过仓库根目录导入备份工具。
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import backup as backup_tool  # noqa: E402  （需先补 sys.path）

COURSE_URL = "https://example.org/course"
LESSON_URL = "https://example.org/course/lesson-1"


class HomePageTests(TestCase):
    """首页功能测试。"""

    def test_homepage_returns_200(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def test_homepage_uses_expected_template(self):
        response = self.client.get("/")
        self.assertTemplateUsed(response, "base.html")
        self.assertTemplateUsed(response, "core/home.html")

    def test_homepage_contains_chinese_title_and_nav(self):
        response = self.client.get("/")
        html = response.content.decode("utf-8")
        self.assertIn("NeuroLab", html)
        self.assertIn("个人神经科学学习与科研中心", html)
        for name in ["课程", "知识", "文献", "实验", "研究"]:
            self.assertIn(name, html)
        self.assertIn('href="/research/"', html)

    def test_response_is_utf8(self):
        response = self.client.get("/")
        self.assertIn("charset=utf-8", response["Content-Type"].lower())


class LocalOnlySettingsTests(TestCase):
    """确认网站只面向本机访问。"""

    def test_allowed_hosts_are_local_only(self):
        allowed = list(settings.ALLOWED_HOSTS)
        self.assertIn("127.0.0.1", allowed)
        # 测试期间 Django 会自动追加 testserver，其余必须是本机名称
        for host in allowed:
            self.assertIn(host, {"127.0.0.1", "localhost", "testserver"})
        self.assertNotIn("0.0.0.0", allowed)
        self.assertNotIn("*", allowed)

    def test_database_is_local_sqlite(self):
        self.assertEqual(
            settings.DATABASES["default"]["ENGINE"], "django.db.backends.sqlite3"
        )

    def test_local_host_request_succeeds(self):
        response = Client().get("/", HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 200)

    def test_non_local_host_is_rejected(self):
        try:
            response = Client().get("/", HTTP_HOST="example.com")
        except DisallowedHost:
            return  # 直接抛出 DisallowedHost 也算被拒绝
        self.assertEqual(response.status_code, 400)


class TopicModelTests(TestCase):
    """主题模型：中文名展示、英文短名规则与层级关系。"""

    def test_str_returns_chinese_name(self):
        topic = Topic.objects.create(slug="action-potential", name="动作电位")
        self.assertEqual(str(topic), "动作电位")

    def test_slug_must_be_unique(self):
        Topic.objects.create(slug="action-potential", name="动作电位")
        duplicate = Topic(slug="action-potential", name="动作电位（重复）")
        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_slug_rejects_chinese_characters(self):
        topic = Topic(slug="动作电位", name="动作电位")
        with self.assertRaises(ValidationError):
            topic.full_clean()

    def test_parent_and_children_relation(self):
        parent = Topic.objects.create(slug="neurophysiology", name="神经生理学")
        child = Topic.objects.create(
            slug="action-potential", name="动作电位", parent=parent
        )
        self.assertEqual(child.parent, parent)
        self.assertEqual(list(parent.children.all()), [child])


class ResourceModelTests(TestCase):
    """资源模型：类型/状态、链接白名单与进度统计。"""

    def setUp(self):
        self.topic = Topic.objects.create(
            slug="computational-neuroscience", name="计算神经科学"
        )
        self.course = Resource.objects.create(
            type=Resource.Type.COURSE,
            title="Neuromatch Academy",
            url=COURSE_URL,
            topic=self.topic,
            status=Resource.Status.DOING,
        )

    def test_str_returns_title(self):
        self.assertEqual(str(self.course), "Neuromatch Academy")

    def test_default_status_is_todo(self):
        tool = Resource.objects.create(
            type=Resource.Type.TOOL, title="Brian2", url="https://brian2.readthedocs.io"
        )
        self.assertEqual(tool.status, Resource.Status.TODO)

    def test_lesson_requires_course_parent(self):
        lesson = Resource(type=Resource.Type.LESSON, title="第 1 章", url=LESSON_URL)
        with self.assertRaises(ValidationError):
            lesson.full_clean()

    def test_lesson_parent_must_be_course(self):
        tool = Resource.objects.create(
            type=Resource.Type.TOOL, title="Brian2", url="https://brian2.readthedocs.io"
        )
        lesson = Resource(
            type=Resource.Type.LESSON,
            title="第 1 章",
            url=LESSON_URL,
            parent_resource=tool,
        )
        with self.assertRaises(ValidationError):
            lesson.full_clean()

    def test_non_lesson_cannot_have_parent(self):
        tool = Resource(
            type=Resource.Type.TOOL,
            title="MNE-Python",
            url="https://mne.tools",
            parent_resource=self.course,
        )
        with self.assertRaises(ValidationError):
            tool.full_clean()

    def test_url_must_be_http_or_https(self):
        for bad_url in ["javascript:alert(1)", "ftp://example.org/file.zip"]:
            resource = Resource(type=Resource.Type.TOOL, title="坏链接", url=bad_url)
            with self.assertRaises(ValidationError):
                resource.full_clean()

    def test_lesson_is_allowed_with_course_parent(self):
        lesson = Resource(
            type=Resource.Type.LESSON,
            title="第 1 章",
            url=LESSON_URL,
            parent_resource=self.course,
        )
        lesson.full_clean()  # 不应抛异常
        self.assertEqual(lesson.parent_resource, self.course)

    def test_progress_counts_lessons(self):
        Resource.objects.create(
            type=Resource.Type.LESSON,
            title="第 1 章",
            url=LESSON_URL,
            parent_resource=self.course,
            status=Resource.Status.DONE,
        )
        Resource.objects.create(
            type=Resource.Type.LESSON,
            title="第 2 章",
            url=LESSON_URL,
            parent_resource=self.course,
        )
        self.assertEqual(self.course.lesson_total, 2)
        self.assertEqual(self.course.lesson_done, 1)
        self.assertEqual(self.course.progress_label, "1/2 章")

    def test_progress_label_empty_without_lessons(self):
        self.assertEqual(self.course.progress_label, "")


class AdminRegistrationTests(TestCase):
    """确认两个模型已注册到后台，且后台要求登录。"""

    def test_models_are_registered(self):
        self.assertTrue(django_admin.site.is_registered(Topic))
        self.assertTrue(django_admin.site.is_registered(Resource))

    def test_admin_index_requires_login(self):
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_changelist_requires_login(self):
        response = self.client.get(reverse("admin:core_resource_changelist"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_admin_pages_render_for_superuser(self):
        user = get_user_model().objects.create_superuser(
            username="tester", email="tester@example.com", password="test-only-password"
        )
        self.client.force_login(user)
        urls = [
            reverse("admin:core_topic_changelist"),
            reverse("admin:core_topic_add"),
            reverse("admin:core_resource_changelist"),
            reverse("admin:core_resource_add"),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

    def test_zotero_models_are_registered_readonly(self):
        self.assertTrue(django_admin.site.is_registered(ZoteroItem))
        self.assertTrue(django_admin.site.is_registered(ZoteroCacheState))
        user = get_user_model().objects.create_superuser(
            username="zotero-admin",
            email="zotero@example.com",
            password="test-only-password",
        )
        self.client.force_login(user)
        for model in (ZoteroItem, ZoteroCacheState):
            model_admin = django_admin.site._registry[model]
            self.assertFalse(model_admin.has_add_permission(None))
            self.assertFalse(model_admin.has_change_permission(None))
            self.assertFalse(model_admin.has_delete_permission(None))
            changelist = reverse(f"admin:core_{model._meta.model_name}_changelist")
            self.assertEqual(self.client.get(changelist).status_code, 200)


class HomePageDataTests(TestCase):
    """首页必须展示真实课程、主题与进度。"""

    def setUp(self):
        self.topic = Topic.objects.create(slug="action-potential", name="动作电位")
        self.course = Resource.objects.create(
            type=Resource.Type.COURSE,
            title="Neuromatch Academy",
            url=COURSE_URL,
            topic=self.topic,
            status=Resource.Status.DOING,
        )
        Resource.objects.create(
            type=Resource.Type.LESSON,
            title="第 1 章：神经元",
            url=LESSON_URL,
            parent_resource=self.course,
            status=Resource.Status.DONE,
        )
        Resource.objects.create(
            type=Resource.Type.LESSON,
            title="第 2 章：突触",
            url=LESSON_URL,
            parent_resource=self.course,
        )

    def test_course_title_and_link_appear(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("Neuromatch Academy", html)
        self.assertIn(COURSE_URL, html)

    def test_topic_and_status_appear(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("动作电位", html)
        self.assertIn("学习中", html)

    def test_progress_is_summarised_from_lessons(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("1/2 章", html)

    def test_lessons_are_not_listed_as_courses(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertNotIn("第 1 章：神经元", html)

    def test_courses_in_progress_are_listed_first(self):
        Resource.objects.create(
            type=Resource.Type.COURSE,
            title="已经学完的课程",
            url=COURSE_URL,
            status=Resource.Status.DONE,
        )
        html = self.client.get("/").content.decode("utf-8")
        self.assertLess(html.index("Neuromatch Academy"), html.index("已经学完的课程"))

    def test_lab_and_research_are_live(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("研究", html)
        self.assertNotIn("研究模块规划中", html)
        self.assertIn('href="/notes/"', html)
        self.assertIn('href="/papers/"', html)
        self.assertIn('href="/lab/"', html)


class HomePageEmptyStateTests(TestCase):
    """数据库为空时，首页要给出去后台录入的明确指引。"""

    def test_empty_database_shows_guidance(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("还没有录入课程", html)
        self.assertIn("还没有录入主题", html)
        self.assertIn('href="/admin/"', html)


NOTE_TEMPLATE = """---
id: {note_id}
title: {title}
topics: [{topics}]
kind: {kind}
provenance: {provenance}
sources:
  - https://example.org/source
---

{body}
"""


class NotesBaseTestCase(TestCase):
    """把 NOTES_ROOT 指向临时目录，绝不读写真实的 vault/notes。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._override = override_settings(NOTES_ROOT=self.root)
        self._override.enable()
        self.addCleanup(self._override.disable)

    def write_note(self, name, text, encoding="utf-8"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)
        return path

    def build_note(
        self,
        name,
        note_id="note-1",
        title="动作电位基础",
        topics="action-potential",
        kind="learning",
        provenance="human",
        body="神经元产生动作电位。",
    ):
        return self.write_note(
            name,
            NOTE_TEMPLATE.format(
                note_id=note_id,
                title=title,
                topics=topics,
                kind=kind,
                provenance=provenance,
                body=body,
            ),
        )


class NoteParsingTests(NotesBaseTestCase):
    """A3：frontmatter 解析与缺省回退。"""

    def test_frontmatter_fields_are_parsed(self):
        self.build_note(
            "动作电位.md",
            note_id="ap-001",
            title="动作电位基础",
            topics="action-potential, neurophysiology",
            kind="question",
            provenance="ai-edited",
        )
        note = notes.read_note("动作电位.md")
        self.assertEqual(note.note_id, "ap-001")
        self.assertEqual(note.title, "动作电位基础")
        self.assertEqual(note.topic_slugs, ["action-potential", "neurophysiology"])
        self.assertEqual(note.kind, "question")
        self.assertEqual(note.provenance, "ai-edited")
        self.assertIn("神经元", note.body)
        self.assertEqual(note.sources, ["https://example.org/source"])
        self.assertEqual(note.warnings, [])

    def test_missing_frontmatter_uses_first_heading(self):
        self.write_note("突触.md", "# 突触传递\n\n突触是神经元之间的连接。\n")
        note = notes.read_note("突触.md")
        self.assertEqual(note.title, "突触传递")
        self.assertTrue(note.note_id.startswith("auto-"))
        self.assertEqual(note.kind, "learning")
        self.assertEqual(note.provenance, "human")

    def test_filename_is_fallback_title(self):
        self.write_note("神经编码.md", "没有标题的正文。\n")
        self.assertEqual(notes.read_note("神经编码.md").title, "神经编码")

    def test_invalid_yaml_warns_but_body_is_kept(self):
        self.write_note(
            "坏元数据.md", "---\ntitle: [未闭合\n---\n# 坏元数据标题\n正文\n"
        )
        note = notes.read_note("坏元数据.md")
        self.assertEqual(note.title, "坏元数据标题")
        self.assertTrue(any("frontmatter" in warning for warning in note.warnings))

    def test_unknown_kind_and_provenance_fall_back(self):
        self.build_note("未知类型.md", kind="dream", provenance="robot")
        note = notes.read_note("未知类型.md")
        self.assertEqual(note.kind, "learning")
        self.assertEqual(note.provenance, "human")
        self.assertEqual(
            len([w for w in note.warnings if "不在允许范围" in w]), 2
        )

    def test_sources_must_be_http(self):
        self.write_note(
            "来源.md",
            "---\ntitle: 来源\nsources:\n"
            "  - javascript:alert(1)\n  - https://example.org/ok\n---\n正文\n",
        )
        note = notes.read_note("来源.md")
        self.assertEqual(note.sources, ["https://example.org/ok"])
        self.assertTrue(any("来源链接" in warning for warning in note.warnings))

    def test_gbk_note_is_decoded(self):
        self.write_note(
            "国标编码.md",
            "# 动作电位\n\n钠离子内流产生去极化。\n",
            encoding="gb18030",
        )
        note = notes.read_note("国标编码.md")
        self.assertIn("钠离子内流", note.body)


class NoteRebuildTests(NotesBaseTestCase):
    """A3：索引重建只同步数据库，不改动 Markdown 原文。"""

    def setUp(self):
        super().setUp()
        self.topic = Topic.objects.create(slug="action-potential", name="动作电位")

    def test_rebuild_creates_rows_and_links_topics(self):
        self.build_note("动作电位.md", topics="action-potential")
        report = notes.rebuild_index()
        self.assertEqual(report.created, 1)
        row = NoteIndex.objects.get()
        self.assertEqual(row.relative_path, "动作电位.md")
        self.assertEqual(list(row.topics.all()), [self.topic])

    def test_second_rebuild_is_idempotent(self):
        self.build_note("动作电位.md")
        notes.rebuild_index()
        report = notes.rebuild_index()
        self.assertEqual(
            (report.created, report.updated, report.removed),
            (0, 0, 0),
        )
        self.assertEqual(report.unchanged, 1)

    def test_modified_title_is_updated(self):
        self.build_note("动作电位.md", title="旧标题")
        notes.rebuild_index()
        self.build_note("动作电位.md", title="新标题")
        report = notes.rebuild_index()
        self.assertEqual(report.updated, 1)
        self.assertEqual(NoteIndex.objects.get().title, "新标题")

    def test_deleted_file_removes_row(self):
        path = self.build_note("动作电位.md")
        notes.rebuild_index()
        path.unlink()
        report = notes.rebuild_index()
        self.assertEqual(report.removed, 1)
        self.assertFalse(NoteIndex.objects.exists())

    def test_rebuild_never_changes_note_file(self):
        path = self.build_note("动作电位.md")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        notes.rebuild_index()
        notes.rebuild_index()
        after = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(before, after)

    def test_duplicate_note_id_is_skipped(self):
        self.build_note("a.md", note_id="same-id", title="A")
        self.build_note("b.md", note_id="same-id", title="B")
        report = notes.rebuild_index()
        self.assertEqual(NoteIndex.objects.count(), 1)
        self.assertEqual(report.skipped, 1)
        self.assertTrue(any("重复" in warning for warning in report.warnings))

    def test_dry_run_writes_nothing(self):
        self.build_note("动作电位.md")
        report = notes.rebuild_index(dry_run=True)
        self.assertEqual(report.created, 1)
        self.assertFalse(NoteIndex.objects.exists())

    def test_internal_dirs_are_ignored(self):
        self.build_note(".obsidian/workspace.md")
        self.build_note("正常.md")
        notes.rebuild_index()
        self.assertEqual(NoteIndex.objects.count(), 1)

    def test_missing_root_keeps_existing_rows(self):
        self.build_note("动作电位.md")
        notes.rebuild_index()
        with override_settings(NOTES_ROOT=self.root / "不存在的目录"):
            report = notes.rebuild_index()
        self.assertEqual(report.removed, 0)
        self.assertEqual(NoteIndex.objects.count(), 1)
        self.assertTrue(report.warnings)

    def test_unknown_topic_slug_is_reported(self):
        self.build_note("动作电位.md", topics="action-potential, not-created")
        report = notes.rebuild_index()
        self.assertTrue(any("not-created" in w for w in report.warnings))

    def test_deleting_topic_unlinks_notes_but_keeps_files(self):
        path = self.build_note("动作电位.md", topics="action-potential")
        notes.rebuild_index()
        self.topic.delete()
        self.assertFalse(NoteIndex.objects.get().topics.exists())
        self.assertTrue(path.exists())
        report = notes.rebuild_index()
        self.assertTrue(any("action-potential" in w for w in report.warnings))

    def test_topic_created_after_indexing_links_on_next_rebuild(self):
        """文件没变、主题后来才建好，重建也应补上关联（A3 验收问题回归）。"""
        path = self.build_note("动作电位.md", topics="action-potential")
        self.topic.delete()
        notes.rebuild_index()
        self.assertFalse(NoteIndex.objects.get().topics.exists())

        topic = Topic.objects.create(slug="action-potential", name="动作电位")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        report = notes.rebuild_index()
        after = hashlib.sha256(path.read_bytes()).hexdigest()

        self.assertEqual(report.updated, 1)
        self.assertEqual(report.unchanged, 0)
        self.assertEqual(list(NoteIndex.objects.get().topics.all()), [topic])
        self.assertEqual(before, after)

    def test_unknown_topic_warns_with_closest_slug(self):
        """短名拼错时提示最接近的已录入短名，方便自查。"""
        self.build_note("动作电位.md", topics="action-pontential")
        report = notes.rebuild_index()
        self.assertTrue(
            any("最接近的已有短名：action-potential" in w for w in report.warnings)
        )


class NoteSearchTests(NotesBaseTestCase):
    """A3：中文包含匹配（标题优先，其次正文）。"""

    def setUp(self):
        super().setUp()
        self.write_note("动作电位.md", "# 动作电位\n\n神经元受到刺激后产生动作电位。\n")
        self.write_note("突触.md", "# 突触传递\n\n突触前膜释放神经递质。\n")
        notes.rebuild_index()

    def test_chinese_keywords_match_body(self):
        for keyword in ["神经", "突触", "动作电位"]:
            result = notes.search_notes(keyword)
            self.assertTrue(result.hits, keyword)

    def test_title_match_comes_first(self):
        result = notes.search_notes("突触")
        self.assertEqual(result.hits[0].note.title, "突触传递")
        self.assertEqual(result.hits[0].matched, "meta")

    def test_body_match_provides_snippet(self):
        result = notes.search_notes("神经递质")
        self.assertTrue(result.hits)
        self.assertIn("神经递质", result.hits[0].snippet)
        self.assertEqual(result.hits[0].matched, "body")

    def test_no_match_returns_empty(self):
        self.assertEqual(notes.search_notes("量子色动力学").hits, [])

    def test_percent_is_not_a_wildcard(self):
        self.assertEqual(notes.search_notes("%").hits, [])


class NotePathSafetyTests(NotesBaseTestCase):
    """A3：只允许读取笔记目录内的 .md 文件。"""

    def test_parent_traversal_is_rejected(self):
        outside = self.root.parent / "neurolab-secret.md"
        outside.write_text("机密", encoding="utf-8")
        self.addCleanup(outside.unlink, missing_ok=True)
        with self.assertRaises(notes.UnsafeNotePath):
            notes.read_note("../neurolab-secret.md")

    def test_absolute_path_is_rejected(self):
        path = self.build_note("动作电位.md")
        with self.assertRaises(notes.UnsafeNotePath):
            notes.read_note(str(path))

    def test_non_markdown_is_rejected(self):
        self.write_note("秘密.txt", "不是笔记")
        with self.assertRaises(notes.UnsafeNotePath):
            notes.read_note("秘密.txt")

    def test_missing_file_is_rejected(self):
        with self.assertRaises(notes.UnsafeNotePath):
            notes.read_note("不存在.md")

    def test_symlink_escape_is_rejected(self):
        outside = self.root.parent / "neurolab-outside-note.md"
        outside.write_text("# 外部\n", encoding="utf-8")
        self.addCleanup(outside.unlink, missing_ok=True)
        link = self.root / "链接.md"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境不允许创建符号链接")
        with self.assertRaises(notes.UnsafeNotePath):
            notes.read_note("链接.md")


class NotesViewTests(NotesBaseTestCase):
    """A3：笔记列表、搜索、正文阅读与首页联动。"""

    def setUp(self):
        super().setUp()
        self.topic = Topic.objects.create(slug="action-potential", name="动作电位")
        self.path = self.build_note(
            "动作电位.md", title="动作电位基础", topics="action-potential"
        )
        notes.rebuild_index()
        self.note = NoteIndex.objects.get()

    def test_notes_list_renders_index(self):
        response = self.client.get("/notes/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/notes_list.html")
        self.assertContains(response, "动作电位基础")
        self.assertContains(response, "动作电位")

    def test_search_endpoint_finds_body_match(self):
        response = self.client.get("/notes/", {"q": "神经元"})
        self.assertContains(response, "动作电位基础")
        self.assertContains(response, "命中正文")

    def test_search_without_match_shows_message(self):
        response = self.client.get("/notes/", {"q": "量子色动力学"})
        self.assertContains(response, "没有找到包含")

    def test_detail_renders_body(self):
        response = self.client.get(f"/notes/{self.note.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "神经元产生动作电位")

    def test_detail_escapes_html_in_body(self):
        self.build_note(
            "脚本.md",
            note_id="xss-1",
            title="脚本",
            body="<script>alert(1)</script>",
        )
        notes.rebuild_index()
        row = NoteIndex.objects.get(note_id="xss-1")
        html = self.client.get(f"/notes/{row.pk}/").content.decode("utf-8")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_detail_missing_file_returns_404(self):
        self.path.unlink()
        response = self.client.get(f"/notes/{self.note.pk}/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "重建索引", status_code=404)

    def test_detail_unknown_note_returns_404(self):
        self.assertEqual(self.client.get("/notes/9999/").status_code, 404)

    def test_homepage_shows_recent_notes(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("最近笔记", html)
        self.assertIn("动作电位基础", html)
        self.assertIn('href="/notes/"', html)
        self.assertIn(f'/notes/{self.note.pk}/?from=home', html)
        self.assertContains(self.client.get(f"/notes/{self.note.pk}/?from=home"), '/#notes')

    def test_reading_context_uses_fixed_local_return_path(self):
        response = self.client.get(f"/notes/{self.note.pk}/", {
            "q": "A & B", "page": 2, "next": "https://example.org/"
        })
        self.assertContains(response, f'/notes/?q=A+%26+B&amp;page=2#note-{self.note.pk}')
        self.assertNotContains(response, 'href="https://example.org/"')


class NoteIndexAdminTests(NotesBaseTestCase):
    """A3：后台只读展示与重建动作。"""

    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_superuser(
            username="tester", email="tester@example.com", password="test-only-password"
        )
        self.client.force_login(self.user)

    def test_model_is_registered(self):
        self.assertTrue(django_admin.site.is_registered(NoteIndex))

    def test_changelist_renders(self):
        url = reverse("admin:core_noteindex_changelist")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_add_is_disabled(self):
        url = reverse("admin:core_noteindex_add")
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_delete_is_disabled(self):
        self.build_note("动作电位.md")
        notes.rebuild_index()
        row = NoteIndex.objects.get()
        model_admin = django_admin.site._registry[NoteIndex]
        self.assertFalse(model_admin.has_delete_permission(None, row))

    def test_rebuild_action_refreshes_titles(self):
        self.build_note("动作电位.md", title="旧标题")
        notes.rebuild_index()
        row = NoteIndex.objects.get()
        self.build_note("动作电位.md", title="新标题")
        response = self.client.post(
            reverse("admin:core_noteindex_changelist"),
            {"action": "rebuild_index_action", "_selected_action": [str(row.pk)]},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(NoteIndex.objects.get().title, "新标题")






class BackupToolTests(SimpleTestCase):
    """A4：备份清单、哈希复核与恢复保护；全部使用临时目录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "db.sqlite3"
        connection = sqlite3.connect(self.db_path)
        connection.executescript(
            "CREATE TABLE core_topic (id INTEGER PRIMARY KEY, slug TEXT, name TEXT);"
            "CREATE TABLE core_resource (id INTEGER PRIMARY KEY, title TEXT);"
            "CREATE TABLE core_noteindex "
            "(id INTEGER PRIMARY KEY, relative_path TEXT, title TEXT);"
            "CREATE TABLE auth_user (id INTEGER PRIMARY KEY, username TEXT);"
            "INSERT INTO core_topic VALUES (1, 'action-potential', '动作电位');"
            "INSERT INTO core_resource VALUES (1, '示例课程');"
            "INSERT INTO core_noteindex VALUES (1, 'a.md', '笔记 A');"
            "INSERT INTO auth_user VALUES (1, 'tester');"
        )
        connection.commit()
        connection.close()

        self.notes_root = self.root / "notes"
        (self.notes_root / "子目录").mkdir(parents=True)
        (self.notes_root / "a.md").write_text("# 笔记 A\n\n正文\n", encoding="utf-8")
        (self.notes_root / "子目录" / "b.md").write_text("# 笔记 B\n", encoding="utf-8")
        (self.notes_root / ".obsidian").mkdir()
        (self.notes_root / ".obsidian" / "x.md").write_text(
            "# 不应备份\n", encoding="utf-8"
        )
        self.backups_root = self.root / "backups"

    def _create(self):
        return backup_tool.create_backup(
            self.db_path, self.notes_root, self.backups_root
        )

    def test_create_writes_manifest_and_checksums(self):
        snapshot, manifest = self._create()

        self.assertTrue(snapshot.is_dir())
        stored = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["format"], backup_tool.FORMAT_VERSION)
        self.assertEqual(stored["database"]["integrity_check"], "ok")
        self.assertEqual(
            stored["database"]["row_counts"],
            {
                "core_topic": 1,
                "core_resource": 1,
                "core_noteindex": 1,
                "auth_user": 1,
            },
        )
        self.assertEqual(stored["notes"]["count"], 2)
        self.assertEqual(
            [item["path"] for item in stored["notes"]["files"]],
            ["a.md", "子目录/b.md"],
        )
        self.assertTrue(
            any("obsidian" in item for item in stored["skipped"]),
            stored["skipped"],
        )
        checksums = (snapshot / "checksums.sha256").read_text(encoding="utf-8")
        self.assertEqual(len(checksums.strip().splitlines()), 3)
        self.assertEqual(manifest["notes"]["count"], 2)

        report = backup_tool.verify_snapshot(snapshot)
        self.assertEqual(report["checked"], 3)
        self.assertEqual(report["notes"], 2)
        self.assertEqual(report["extras"], [])

    def test_create_keeps_source_notes_untouched(self):
        before = {
            path: backup_tool.sha256_file(self.notes_root / path)
            for path in ("a.md", "子目录/b.md")
        }
        snapshot, _manifest = self._create()
        for path, digest in before.items():
            self.assertEqual(backup_tool.sha256_file(self.notes_root / path), digest)
            self.assertEqual(
                backup_tool.sha256_file(snapshot / "notes" / path), digest
            )

    def test_verify_detects_tampered_note(self):
        snapshot, _manifest = self._create()
        note = snapshot / "notes" / "a.md"
        note.write_text("# 笔记 A\n\n改文\n", encoding="utf-8")
        with self.assertRaisesMessage(backup_tool.BackupError, "哈希不符"):
            backup_tool.verify_snapshot(snapshot)


    def test_restore_into_empty_directory(self):
        snapshot, _manifest = self._create()
        target = self.root / "restore-target"
        result = backup_tool.restore_snapshot(snapshot, target)

        self.assertEqual(result["checked"], 3)
        self.assertEqual(result["notes"], 2)
        self.assertTrue((target / "db.sqlite3").is_file())
        self.assertEqual(
            backup_tool.sha256_file(target / "notes" / "子目录" / "b.md"),
            backup_tool.sha256_file(snapshot / "notes" / "子目录" / "b.md"),
        )
        self.assertEqual(
            backup_tool.database_report(target / "db.sqlite3")["integrity_check"],
            "ok",
        )

    def test_restore_accepts_existing_empty_directory(self):
        snapshot, _manifest = self._create()
        target = self.root / "empty-target"
        target.mkdir()
        backup_tool.restore_snapshot(snapshot, target)
        self.assertTrue((target / "manifest.json").is_file())

    def test_restore_refuses_non_empty_target(self):
        snapshot, _manifest = self._create()
        target = self.root / "occupied"
        target.mkdir()
        marker = target / "keep.txt"
        marker.write_text("不要覆盖", encoding="utf-8")

        with self.assertRaisesMessage(backup_tool.BackupError, "拒绝覆盖"):
            backup_tool.restore_snapshot(snapshot, target)

        self.assertEqual(marker.read_text(encoding="utf-8"), "不要覆盖")
        self.assertFalse((target / "db.sqlite3").exists())

    def test_restore_verifies_before_writing(self):
        snapshot, _manifest = self._create()
        (snapshot / "notes" / "a.md").write_text(
            "# 笔记 A\n\n改文\n", encoding="utf-8"
        )
        target = self.root / "never-created"

        with self.assertRaises(backup_tool.BackupError):
            backup_tool.restore_snapshot(snapshot, target)
        self.assertFalse(target.exists())

    def test_settings_env_overrides_point_to_restored_copy(self):
        env = os.environ.copy()
        env["NEUROLAB_DB"] = str(self.root / "env.sqlite3")
        env["NEUROLAB_NOTES_ROOT"] = str(self.notes_root)
        result = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "web" / "manage.py"),
                "shell",
                "-c",
                "from django.conf import settings;"
                "print(settings.DATABASES['default']['NAME']);"
                "print(settings.NOTES_ROOT)",
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            Path(lines[-2]).resolve(), (self.root / "env.sqlite3").resolve()
        )
        self.assertEqual(Path(lines[-1]).resolve(), self.notes_root.resolve())


# ---------------------------------------------------------------------------
# A5：Zotero Local API 测试桩与测试数据
# ---------------------------------------------------------------------------


def make_zotero_item(
    key="AAAA1111",
    title="示例论文",
    item_type="journalArticle",
    year="2020-03",
    doi="10.0000/example",
    url="https://example.org/paper",
    creators="示例作者",
    deleted=False,
    parent_item="",
):
    """构造一条假 Zotero 条目；只用于本机测试桩，不包含真实文献。"""
    data = {
        "key": key,
        "itemType": item_type,
        "title": title,
        "creators": [
            {"creatorType": "author", "firstName": "Ada", "lastName": creators}
        ],
        "date": year,
        "DOI": doi,
        "url": url,
        "deleted": deleted,
    }
    if parent_item:
        data["parentItem"] = parent_item
    return {
        "key": key,
        "version": 1,
        "data": data,
        "meta": {"creatorSummary": creators, "parsedDate": year},
    }


class _ZoteroStubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send(self, status, body=b"", headers=None):
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        stub = self.server.stub
        stub.requests.append(("GET", self.path))
        parsed = urlparse(self.path)

        if parsed.path == "/api/":
            if stub.redirect_probe:
                self._send(302, headers={"Location": "/api/redirected"})
                return
            if stub.probe_status != 200:
                self._send(stub.probe_status)
                return
            headers = {"Zotero-API-Version": stub.api_version}
            if stub.server_id is not None:
                headers["Zotero-Server-ID"] = stub.server_id
            self._send(200, b"Nothing to see here.", headers)
            return

        if parsed.path == "/api/users/0/items/top":
            if stub.items_status != 200:
                self._send(stub.items_status)
                return
            query = parse_qs(parsed.query)
            start = int(query.get("start", ["0"])[0])
            limit = int(query.get("limit", ["100"])[0])
            if stub.ignore_start:
                start = 0
            page = stub.items[start : start + limit]
            body = (
                stub.raw_body
                if stub.raw_body is not None
                else json.dumps(page, ensure_ascii=False).encode("utf-8")
            )
            total = (
                len(stub.items) if stub.total_override is None else stub.total_override
            )
            headers = {"Zotero-API-Version": stub.api_version}
            item_server_id = (
                stub.item_server_id
                if stub.item_server_id is not None
                else stub.server_id
            )
            if item_server_id is not None:
                headers["Zotero-Server-ID"] = item_server_id
            if not stub.omit_total:
                headers["Total-Results"] = str(total)
            self._send(200, body, headers)
            return

        self._send(404)


class ZoteroStub:
    """线程化的本机 HTTP 桩；测试从不访问真实 Zotero。"""

    def __init__(
        self,
        items=None,
        server_id="TESTSRV1",
        api_version="3",
        probe_status=200,
        items_status=200,
        item_server_id=None,
        total_override=None,
        ignore_start=False,
        omit_total=False,
        raw_body=None,
        redirect_probe=False,
    ):
        self.items = list(items or [])
        self.server_id = server_id
        self.api_version = api_version
        self.probe_status = probe_status
        self.items_status = items_status
        self.item_server_id = item_server_id
        self.total_override = total_override
        self.ignore_start = ignore_start
        self.omit_total = omit_total
        self.raw_body = raw_body
        self.redirect_probe = redirect_probe
        self.requests = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _ZoteroStubHandler)
        self.httpd.stub = self
        self.httpd.daemon_threads = True
        self._closed = False
        self.thread = threading.Thread(
            target=lambda: self.httpd.serve_forever(poll_interval=0.02),
            daemon=True,
        )
        self.thread.start()

    @property
    def api_root(self):
        port = self.httpd.server_address[1]
        return f"http://127.0.0.1:{port}/api/"

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def start_zotero_stub(case, **kwargs):
    """启动测试桩并把 settings 指向它；测试结束自动关闭。"""
    stub = ZoteroStub(**kwargs)
    case.addCleanup(stub.close)
    override = override_settings(
        ZOTERO_API_ROOT=stub.api_root,
        ZOTERO_TIMEOUT=0.5,
        ZOTERO_SYNC_TIMEOUT=0.5,
        ZOTERO_PAGE_LIMIT=2,
        ZOTERO_MAX_PAGES=10,
        ZOTERO_MAX_ITEMS=100,
    )
    override.enable()
    case.addCleanup(override.disable)
    return stub


def closed_api_root():
    """返回一个刚释放的本机端口，用来模拟 Zotero 已关闭。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return f"http://127.0.0.1:{port}/api/"


def create_cache_state(server_id="TESTSRV1"):
    state, _created = ZoteroCacheState.objects.update_or_create(
        pk=1,
        defaults={
            "server_id": server_id,
            "api_version": "3",
            "synced_at": timezone.now(),
        },
    )
    return state


def create_cached_item(
    key="AAAA1111",
    title="示例论文",
    item_type="journalArticle",
    creators="示例作者",
    year=2020,
    doi="10.0000/example",
    url="https://example.org/paper",
):
    return ZoteroItem.objects.create(
        item_key=key.upper(),
        item_type=item_type,
        title=title,
        creators=creators,
        year=year,
        doi=doi,
        url=url,
    )


class ZoteroProbeTests(SimpleTestCase):
    """A5：/api/ 探测、Server ID 与本地地址限制。"""

    def setUp(self):
        self.stub = start_zotero_stub(self)

    def test_probe_reads_server_id_and_version(self):
        result = zotero.probe()
        self.assertTrue(result.ok)
        self.assertEqual(result.server_id, "TESTSRV1")
        self.assertEqual(result.api_version, "3")
        self.assertEqual(self.stub.requests[0][0], "GET")

    def test_probe_403_means_local_api_disabled(self):
        self.stub.probe_status = 403
        result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_DISABLED)
        self.assertIn("允许其他应用程序", result.message)

    def test_probe_missing_server_id_is_rejected(self):
        self.stub.server_id = None
        result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_NO_SERVER_ID)
        self.assertFalse(result.ok)

    def test_probe_invalid_server_id_is_rejected(self):
        self.stub.server_id = "bad id!"
        result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_ERROR)

    def test_probe_unsupported_api_version_is_rejected(self):
        self.stub.api_version = "2"
        result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_ERROR)
        self.assertIn("v3", result.message)

    def test_probe_rejects_redirect(self):
        self.stub.redirect_probe = True
        result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_ERROR)
        self.assertIn("重定向", result.message)

    def test_probe_rejects_non_loopback_address(self):
        with override_settings(ZOTERO_API_ROOT="http://example.com/api/"):
            result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_ERROR)
        self.assertIn("本机", result.message)

    def test_probe_offline_is_friendly(self):
        with override_settings(
            ZOTERO_API_ROOT=closed_api_root(), ZOTERO_TIMEOUT=0.2
        ):
            result = zotero.probe()
        self.assertEqual(result.status, zotero.PROBE_UNREACHABLE)
        self.assertIn("未启动", result.message)


class ZoteroParsingTests(SimpleTestCase):
    """A5：条目解析与安全字段处理。"""

    def test_parse_metadata(self):
        item = zotero.parse_item(make_zotero_item(key="abcd1234"))
        self.assertIsNotNone(item)
        self.assertEqual(item.item_key, "ABCD1234")
        self.assertEqual(item.title, "示例论文")
        self.assertEqual(item.type_label, "期刊论文")
        self.assertEqual(item.creators, "示例作者")
        self.assertEqual(item.year, 2020)
        self.assertEqual(item.doi_url, "https://doi.org/10.0000/example")
        self.assertEqual(item.safe_url, "https://example.org/paper")

    def test_parse_skips_children_deleted_and_invalid(self):
        valid = make_zotero_item(key="AAAA1111")
        attachment = make_zotero_item(key="BBBB2222", item_type="attachment")
        child = make_zotero_item(key="CCCC3333", parent_item="AAAA1111")
        deleted = make_zotero_item(key="DDDD4444", deleted=True)
        bad_key = make_zotero_item(key="bad key!")
        blank_title = make_zotero_item(key="EEEE5555", title="   ")
        parsed, skipped = zotero.parse_items(
            [valid, attachment, child, deleted, bad_key, blank_title]
        )
        self.assertEqual([item.item_key for item in parsed], ["AAAA1111"])
        self.assertEqual(skipped, 5)

    def test_creator_fallback_and_year_from_date(self):
        raw = make_zotero_item(key="FFFF6666")
        raw["meta"] = {}
        raw["data"]["creators"] = [
            {"lastName": "Lovelace", "firstName": "Ada"},
            {"lastName": "Turing", "firstName": "Alan"},
        ]
        raw["data"]["date"] = "2019-05-01"
        item = zotero.parse_item(raw)
        self.assertEqual(item.creators, "Lovelace Ada; Turing Alan")
        self.assertEqual(item.year, 2019)

    def test_dangerous_urls_are_not_rendered(self):
        item = ZoteroItem(
            item_key="GGGG7777",
            item_type="webpage",
            title="示例",
            url="javascript:alert(1)",
            doi="javascript:alert(1)",
        )
        self.assertEqual(item.safe_url, "")
        self.assertTrue(item.doi_url.startswith("https://doi.org/"))

    def test_http_doi_is_kept_as_http_link(self):
        item = ZoteroItem(
            item_key="HHHH8888",
            item_type="journalArticle",
            title="示例",
            doi="https://doi.org/10.0000/example",
        )
        self.assertEqual(item.doi_url, "https://doi.org/10.0000/example")


class ZoteroSyncTests(TestCase):
    """A5：分页、Server ID 校验、缓存整体替换与失败保留。"""

    def setUp(self):
        self.stub = start_zotero_stub(
            self,
            items=[
                make_zotero_item(key="AAAA1111", title="示例论文一"),
                make_zotero_item(key="BBBB2222", title="示例论文二"),
                make_zotero_item(key="CCCC3333", title="示例论文三"),
            ],
        )

    def _seed_old_cache(self):
        create_cache_state("TESTSRV1")
        create_cached_item(key="OLD00001", title="旧缓存")

    def test_sync_paginates_to_end_and_uses_get_only(self):
        report = zotero.sync_cache()
        self.assertEqual(report.created, 3)
        self.assertEqual(report.fetched, 3)
        self.assertEqual(report.pages, 2)
        self.assertEqual(ZoteroItem.objects.count(), 3)
        state = ZoteroCacheState.objects.get(pk=1)
        self.assertEqual(state.server_id, "TESTSRV1")
        self.assertTrue(state.synced_at)
        self.assertTrue(all(method == "GET" for method, _path in self.stub.requests))
        starts = [
            int(parse_qs(urlparse(path).query)["start"][0])
            for _method, path in self.stub.requests
            if "items/top" in path
        ]
        self.assertEqual(starts, [0, 2])

    def test_sync_replaces_old_cache_and_state(self):
        self._seed_old_cache()
        report = zotero.sync_cache()
        self.assertFalse(ZoteroItem.objects.filter(item_key="OLD00001").exists())
        self.assertEqual(ZoteroItem.objects.count(), 3)
        self.assertEqual(report.server_id, "TESTSRV1")

    def test_failed_fetch_keeps_old_cache(self):
        self._seed_old_cache()
        self.stub.items_status = 500
        with self.assertRaises(zotero.ZoteroUnavailable):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())
        self.assertEqual(ZoteroCacheState.objects.get(pk=1).server_id, "TESTSRV1")

    def test_incomplete_total_keeps_old_cache(self):
        self._seed_old_cache()
        self.stub.total_override = 5
        with self.assertRaises(zotero.ZoteroSyncIncomplete):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_page_safety_cap_keeps_old_cache(self):
        self._seed_old_cache()
        with override_settings(ZOTERO_MAX_PAGES=1):
            with self.assertRaises(zotero.ZoteroSyncIncomplete):
                zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_item_safety_cap_keeps_old_cache(self):
        self._seed_old_cache()
        with override_settings(ZOTERO_MAX_ITEMS=2):
            with self.assertRaises(zotero.ZoteroSyncIncomplete):
                zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_server_id_change_mid_sync_keeps_old_cache(self):
        self._seed_old_cache()
        self.stub.item_server_id = "OTHERSRV"
        with self.assertRaises(zotero.ZoteroServerChanged):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_missing_server_id_on_item_page_keeps_old_cache(self):
        self._seed_old_cache()
        self.stub.item_server_id = ""
        with self.assertRaises(zotero.ZoteroServerChanged):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_duplicate_pages_abort_without_writing(self):
        self._seed_old_cache()
        self.stub.items = [
            make_zotero_item(key="AAAA1111"),
            make_zotero_item(key="BBBB2222"),
        ]
        self.stub.total_override = 4
        self.stub.ignore_start = True
        with self.assertRaises(zotero.ZoteroSyncIncomplete):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_bad_json_keeps_old_cache(self):
        self._seed_old_cache()
        self.stub.raw_body = b"{not json"
        with self.assertRaises(zotero.ZoteroProtocolError):
            zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_oversized_response_keeps_old_cache(self):
        self._seed_old_cache()
        with override_settings(ZOTERO_MAX_RESPONSE_BYTES=20):
            with self.assertRaises(zotero.ZoteroProtocolError):
                zotero.sync_cache()
        self.assertTrue(ZoteroItem.objects.filter(item_key="OLD00001").exists())

    def test_sync_command_reports_counts_only(self):
        out = StringIO()
        call_command("sync_papers", stdout=out)
        text = out.getvalue()
        self.assertIn("Zotero 缓存同步完成", text)
        self.assertIn("新增 3 条", text)
        self.assertEqual(ZoteroItem.objects.count(), 3)


class PapersViewTests(TestCase):
    """A5：文献列表、详情、离线缓存、Server ID 隔离与深链开关。"""

    def setUp(self):
        self.stub = start_zotero_stub(
            self,
            items=[
                make_zotero_item(key="NEW00001", title="新同步论文一"),
                make_zotero_item(key="NEW00002", title="新同步论文二"),
            ],
        )
        create_cache_state("TESTSRV1")
        self.item = create_cached_item(key="AAAA1111", title="示例论文一")

    def test_list_shows_cached_items_when_server_matches(self):
        response = self.client.get("/papers/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/papers_list.html")
        self.assertContains(response, "示例论文一")
        self.assertContains(response, "期刊论文")
        self.assertContains(response, "从 Zotero 刷新缓存")
        self.assertNotContains(response, "旧缓存已隔离")

    def test_list_isolates_cache_when_server_id_changes(self):
        self.stub.server_id = "OTHERSRV"
        response = self.client.get("/papers/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "旧缓存已隔离")
        self.assertNotContains(response, "示例论文一")
        self.assertTrue(ZoteroItem.objects.filter(item_key="AAAA1111").exists())

    def test_paper_lookup_preserves_query_and_cache_boundary(self):
        result = self.client.get("/papers/", {"q":"10.0000/example"})
        self.assertContains(result, '/papers/AAAA1111/?q=10.0000%2Fexample')
        self.assertNotContains(self.client.get("/papers/?q=nomatch"), "示例论文一")
        detail = self.client.get("/papers/AAAA1111/?q=example")
        self.assertContains(detail, '/papers/?q=example#paper-AAAA1111')
        self.stub.server_id = "OTHERSRV"
        self.assertNotContains(self.client.get("/papers/?q=example"), "示例论文一")

    def test_list_hides_cache_when_server_id_is_missing(self):
        self.stub.server_id = None
        response = self.client.get("/papers/")
        self.assertContains(response, "无法确认")
        self.assertNotContains(response, "示例论文一")

    def test_list_shows_last_cache_when_zotero_is_offline(self):
        self.stub.close()
        with override_settings(
            ZOTERO_API_ROOT=closed_api_root(), ZOTERO_TIMEOUT=0.2
        ):
            response = self.client.get("/papers/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "示例论文一")
        self.assertContains(response, "上次成功同步的缓存")

    def test_detail_renders_metadata_and_doi_link(self):
        response = self.client.get("/papers/AAAA1111/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/papers_detail.html")
        self.assertContains(response, "示例论文一")
        self.assertContains(response, "https://doi.org/10.0000/example")
        self.assertContains(response, "AAAA1111")

    def test_detail_offline_still_shows_cache(self):
        self.stub.close()
        with override_settings(
            ZOTERO_API_ROOT=closed_api_root(), ZOTERO_TIMEOUT=0.2
        ):
            response = self.client.get("/papers/AAAA1111/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "示例论文一")

    def test_detail_isolated_cache_does_not_leak_title(self):
        self.stub.server_id = "OTHERSRV"
        response = self.client.get("/papers/AAAA1111/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "文献缓存不可用")
        self.assertNotContains(response, "示例论文一")

    def test_unknown_key_returns_404_when_cache_is_trusted(self):
        self.assertEqual(self.client.get("/papers/ZZZZ9999/").status_code, 404)

    def test_title_is_html_escaped(self):
        create_cached_item(key="XSS00001", title="<script>alert(1)</script>")
        html = self.client.get("/papers/").content.decode("utf-8")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_deep_link_is_enabled_by_default(self):
        html = self.client.get("/papers/AAAA1111/").content.decode("utf-8")
        self.assertIn("zotero://select/library/items/AAAA1111", html)
        self.assertIn("在 Zotero 中选择此条目", html)

    def test_deep_link_can_be_disabled(self):
        with override_settings(ZOTERO_DEEPLINK_ENABLED=False):
            html = self.client.get("/papers/AAAA1111/").content.decode("utf-8")
        self.assertNotIn("zotero://", html)
        self.assertNotIn("在 Zotero 中选择此条目", html)

    def test_sync_post_refreshes_cache(self):
        response = self.client.post(reverse("papers_sync"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "缓存已刷新")
        self.assertEqual(ZoteroItem.objects.count(), 2)
        self.assertFalse(ZoteroItem.objects.filter(item_key="AAAA1111").exists())
        self.assertEqual(ZoteroCacheState.objects.get(pk=1).server_id, "TESTSRV1")

    def test_sync_get_is_rejected(self):
        response = self.client.get(reverse("papers_sync"))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(ZoteroItem.objects.filter(item_key="AAAA1111").exists())

    def test_sync_failure_shows_message_and_keeps_cache(self):
        self.stub.items_status = 500
        response = self.client.post(reverse("papers_sync"), follow=True)
        self.assertContains(response, "未能刷新 Zotero 缓存")
        self.assertContains(response, "示例论文一")
        self.assertTrue(ZoteroItem.objects.filter(item_key="AAAA1111").exists())

    def test_missing_cache_state_hides_orphan_rows(self):
        ZoteroCacheState.objects.all().delete()
        response = self.client.get("/papers/")
        self.assertContains(response, "尚未建立 Zotero 缓存")
        self.assertNotContains(response, "示例论文一")

    def test_empty_cache_shows_guidance(self):
        ZoteroCacheState.objects.all().delete()
        ZoteroItem.objects.all().delete()
        response = self.client.get("/papers/")
        self.assertContains(response, "尚未建立 Zotero 缓存")
        self.assertContains(response, "刷新缓存")

    def test_home_links_to_papers(self):
        html = self.client.get("/").content.decode("utf-8")
        self.assertIn('href="/papers/"', html)
        self.assertIn("文献", html)
        self.assertIn("实验", html)
        self.assertIn("研究", html)
        self.assertIn('href="/research/"', html)


# ---------------------------------------------------------------------------
# A6-3：实验运行记录（只读浏览 data/runs/）
# ---------------------------------------------------------------------------

LAB_RUN_ID = "20260102T030405123456Z-a1b2c3d4"
LAB_RUN_ID_OLDER = "20260101T000000000000Z-0f0f0f0f"
LAB_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"neurolab-figure"


def lab_run_document(
    run_id=LAB_RUN_ID,
    *,
    created_at="2026-01-02T03:04:05.123456Z",
    current_na=0.5,
    spike_count=63,
    mean_rate_hz=63.04,
):
    """构造一份符合 `neurolab.run/1` 的最小 run.json，供读取与页面测试使用。"""
    return {
        "schema_version": "neurolab.run/1",
        "run_id": run_id,
        "created_at_utc": created_at,
        "model": {
            "id": "lif",
            "name": "漏电积分-放电（LIF）",
            "implementation": "lab.sim.lif",
            "source_path": "lab/sim/lif.py",
            "source_sha256": "1" * 64,
            "parameters": {
                "tau_m_ms": 10.0,
                "r_m_mohm": 40.0,
                "v_rest_mv": -70.0,
                "v_threshold_mv": -55.0,
                "v_reset_mv": -70.0,
                "t_refractory_ms": 2.0,
            },
        },
        "simulation": {
            "duration_ms": 1000.0,
            "dt_ms": 0.1,
            "n_steps": 10000,
            "n_samples": 10001,
            "input": {
                "kind": "constant",
                "current_na": current_na,
                "stochastic": False,
                "random_process": "none",
                "seed": None,
            },
        },
        "analysis": {
            "spike_count": spike_count,
            "spike_times_ms": [13.862943611198906, 29.725887222397816],
            "isi_ms": [15.86294361119891],
            "first_spike_ms": 13.862943611198906,
            "last_spike_ms": 997.3654475055304,
            "mean_rate_hz": mean_rate_hz,
            "rheobase_current_na": 0.375,
            "steady_state_voltage_mv": -50.0,
            "is_suprathreshold": True,
            "analytic_rate_hz": 63.040002190641395,
            "isi_max_abs_error_vs_analytic_ms": 9.414691248821327e-14,
        },
        "reproducibility": {
            "deterministic": True,
            "spec_sha256": "2" * 64,
            "result_sha256": "3" * 64,
            "verify_command": (
                ".venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run "
                f"verify data\\runs\\{run_id}"
            ),
        },
        "artifacts": {
            "trace": {"path": "trace.json", "sha256": "4" * 64},
            "figure": {
                "path": "membrane_potential.png",
                "width_px": 1080,
                "height_px": 630,
                "sha256": "5" * 64,
            },
        },
        "environment": {
            "python": "3.13.15",
            "numpy": "2.5.4",
            "matplotlib": "3.11.2",
        },
    }


def write_lab_run(
    root,
    run_id=LAB_RUN_ID,
    document=None,
    *,
    raw_json=None,
    artifact_names=("trace.json", "membrane_potential.png"),
):
    """在临时运行根目录下写一条记录；raw_json 用于构造损坏的 run.json。"""
    directory = Path(root) / run_id
    directory.mkdir(parents=True, exist_ok=True)
    if raw_json is not None:
        (directory / "run.json").write_text(raw_json, encoding="utf-8")
    else:
        payload = document if document is not None else lab_run_document(run_id)
        (directory / "run.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    for name in artifact_names:
        data = LAB_PNG_BYTES if name.endswith(".png") else b'{"schema_version": "neurolab.trace/1"}'
        (directory / name).write_bytes(data)
    return directory


class LabRunReaderTests(SimpleTestCase):
    """`core/lab_runs.py` 的只读解析：排序、容错、路径安全与展示行。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._override = override_settings(LAB_RUNS_ROOT=self.root)
        self._override.enable()
        self.addCleanup(self._override.disable)

    def test_missing_root_returns_empty_list(self):
        with override_settings(LAB_RUNS_ROOT=self.root / "not-created"):
            self.assertEqual(lab_runs.list_lif_runs(), [])

    def test_list_returns_newest_run_first(self):
        write_lab_run(
            self.root,
            LAB_RUN_ID_OLDER,
            lab_run_document(LAB_RUN_ID_OLDER, created_at="2026-01-01T00:00:00Z"),
        )
        write_lab_run(self.root, LAB_RUN_ID)
        runs = lab_runs.list_lif_runs()
        self.assertEqual([run.run_id for run in runs], [LAB_RUN_ID, LAB_RUN_ID_OLDER])
        self.assertTrue(all(run.ok for run in runs))

    def test_list_ignores_directories_that_are_not_run_ids(self):
        write_lab_run(self.root)
        (self.root / "notes").mkdir()
        (self.root / "20260102T030405123456Z-NOTHEX").mkdir()
        self.assertEqual([run.run_id for run in lab_runs.list_lif_runs()], [LAB_RUN_ID])

    def test_broken_json_is_reported_without_hiding_other_runs(self):
        write_lab_run(self.root, raw_json="{不是 JSON")
        write_lab_run(
            self.root,
            LAB_RUN_ID_OLDER,
            lab_run_document(LAB_RUN_ID_OLDER, created_at="2026-01-01T00:00:00Z"),
        )
        runs = {run.run_id: run for run in lab_runs.list_lif_runs()}
        self.assertFalse(runs[LAB_RUN_ID].ok)
        self.assertIn("JSON", runs[LAB_RUN_ID].error)
        self.assertTrue(runs[LAB_RUN_ID_OLDER].ok)

    def test_unknown_schema_is_reported(self):
        document = lab_run_document()
        document["schema_version"] = "neurolab.run/999"
        write_lab_run(self.root, document=document)
        [run] = lab_runs.list_lif_runs()
        self.assertFalse(run.ok)
        self.assertIn("schema_version", run.error)

    def test_run_id_must_match_directory_name(self):
        write_lab_run(self.root, document=lab_run_document(LAB_RUN_ID_OLDER))
        [run] = lab_runs.list_lif_runs()
        self.assertFalse(run.ok)
        self.assertIn("run_id", run.error)

    def test_detail_exposes_parameters_analysis_and_artifacts(self):
        write_lab_run(self.root)
        detail = lab_runs.load_run_detail(LAB_RUN_ID)
        self.assertEqual(detail.schema_version, "neurolab.run/1")
        self.assertEqual(detail.summary.spike_count, 63)
        self.assertAlmostEqual(detail.summary.mean_rate_hz, 63.04)
        self.assertTrue(detail.trace_exists)
        self.assertTrue(detail.figure_exists)
        self.assertEqual(detail.figure_size_bytes, len(LAB_PNG_BYTES))
        self.assertEqual(
            [row["key"] for row in detail.parameter_rows],
            list(lab_runs.PARAMETER_FIELDS),
        )
        # 长列表（spike_times_ms / isi_ms）不进入展示行
        keys = {row["key"] for row in detail.analysis_rows}
        self.assertIn("spike_count", keys)
        self.assertNotIn("spike_times_ms", keys)
        self.assertNotIn("isi_ms", keys)

    def test_missing_artifacts_are_flagged(self):
        write_lab_run(self.root, artifact_names=())
        detail = lab_runs.load_run_detail(LAB_RUN_ID)
        self.assertFalse(detail.trace_exists)
        self.assertFalse(detail.figure_exists)
        self.assertIsNone(detail.trace_size_kb)
        self.assertIsNone(detail.figure_size_kb)

    def test_run_id_traversal_is_rejected(self):
        for run_id in ("..", "../..", "../../web", "a" * 8, ""):
            with self.subTest(run_id=run_id):
                with self.assertRaises(lab_runs.LabRunNotFound):
                    lab_runs.resolve_run_dir(run_id)

    def test_file_whitelist_blocks_other_names(self):
        write_lab_run(self.root)
        for name in ("settings.py", "../run.json", "..\\run.json", "db.sqlite3"):
            with self.subTest(name=name):
                with self.assertRaises(lab_runs.LabRunNotFound):
                    lab_runs.resolve_run_file(LAB_RUN_ID, name)

    def test_missing_file_is_reported(self):
        write_lab_run(self.root, artifact_names=("trace.json",))
        with self.assertRaises(lab_runs.LabRunNotFound):
            lab_runs.resolve_run_file(LAB_RUN_ID, "membrane_potential.png")
        self.assertTrue(lab_runs.resolve_run_file(LAB_RUN_ID, "trace.json").is_file())

    def test_runs_root_uses_settings(self):
        self.assertEqual(lab_runs.runs_root(), self.root)


class LabViewTests(TestCase):
    """实验入口页面：列表、详情、损坏记录与运行产物的只读发送。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._override = override_settings(LAB_RUNS_ROOT=self.root)
        self._override.enable()
        self.addCleanup(self._override.disable)

    def test_lab_index_lists_saved_runs(self):
        write_lab_run(self.root)
        response = self.client.get(reverse("lab_index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, LAB_RUN_ID)
        self.assertContains(response, "63.04")
        self.assertContains(response, f"/lab/runs/{LAB_RUN_ID}/")

    def test_lab_index_empty_state(self):
        response = self.client.get(reverse("lab_index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "还没有保存过运行记录")

    def test_one_spike_is_not_a_zero_frequency_estimate(self):
        document = lab_run_document(current_na=0.375, spike_count=1, mean_rate_hz=0)
        write_lab_run(self.root, document=document)
        for path in ("/", "/lab/", f"/lab/runs/{LAB_RUN_ID}/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, "不足两次，无法估计")
                self.assertNotContains(response, "0.00 Hz")
                self.assertContains(response, "0.375")

    def test_experiment_navigation_is_read_only(self):
        scope = reverse("scope")
        index = reverse("lab_index")
        home = self.client.get("/")
        self.assertContains(home, f'class="nav-item" href="{scope}"', count=1)
        self.assertContains(home, f'href="{scope}" class="signal" id="resume-scope"', count=1)
        self.assertContains(home, '<b>模拟实验</b>')
        demo = self.client.get(scope)
        self.assertContains(demo, "预计算演示")
        self.assertContains(demo, "不会保存新记录")
        self.assertContains(demo, f'href="{index}">实验记录</a>')
        saved = self.client.get(index)
        self.assertContains(saved, f'href="{scope}">单神经元演示</a>')
        self.assertContains(saved, "保存本次运行")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_lab_index_marks_broken_run(self):
        write_lab_run(self.root, raw_json="{")
        response = self.client.get(reverse("lab_index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "无法读取")

    def test_lab_detail_shows_metrics_parameters_and_figure(self):
        write_lab_run(self.root)
        response = self.client.get(reverse("lab_run_detail", args=[LAB_RUN_ID]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        self.assertIn("63", html)
        self.assertIn("膜时间常数", html)
        self.assertIn("10 ms", html)
        self.assertIn(f"/lab/runs/{LAB_RUN_ID}/files/membrane_potential.png", html)
        self.assertIn("neurolab.run/1", html)
        self.assertIn("spec sha256", html)

    def test_unknown_run_returns_404(self):
        response = self.client.get(reverse("lab_run_detail", args=[LAB_RUN_ID]))
        self.assertEqual(response.status_code, 404)

    def test_corrupt_run_detail_explains_error(self):
        write_lab_run(self.root, raw_json="{")
        response = self.client.get(reverse("lab_run_detail", args=[LAB_RUN_ID]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "无法读取")
        self.assertContains(response, "run.json")

    def test_figure_is_served_as_png(self):
        write_lab_run(self.root)
        response = self.client.get(
            reverse("lab_run_file", args=[LAB_RUN_ID, "membrane_potential.png"])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(b"".join(response.streaming_content), LAB_PNG_BYTES)

    def test_trace_downloads_and_run_json_opens_inline(self):
        write_lab_run(self.root)
        trace = self.client.get(
            reverse("lab_run_file", args=[LAB_RUN_ID, "trace.json"])
        )
        self.assertIn("attachment", trace["Content-Disposition"])
        self.assertIn("trace.json", trace["Content-Disposition"])
        self.assertTrue(b"".join(trace.streaming_content).startswith(b"{"))
        raw = self.client.get(reverse("lab_run_file", args=[LAB_RUN_ID, "run.json"]))
        self.assertIn("inline", raw["Content-Disposition"])
        self.assertEqual(raw["Content-Type"], "application/json")
        self.assertIn(b'"neurolab.run/1"', b"".join(raw.streaming_content))

    def test_file_whitelist_and_traversal_are_404(self):
        write_lab_run(self.root)
        urls = [
            reverse("lab_run_file", args=[LAB_RUN_ID, "settings.py"]),
            reverse("lab_run_file", args=[LAB_RUN_ID, "..\\run.json"]),
            "/lab/runs/..%2f..%2fweb/",
            "/lab/runs/not-a-run-id/",
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_home_shows_latest_run_and_links_to_lab(self):
        write_lab_run(self.root)
        response = self.client.get("/")
        html = response.content.decode("utf-8")
        self.assertIn('href="/lab/"', html)
        self.assertIn(LAB_RUN_ID, html)


class WorkspaceModuleTests(TestCase):
    """正式入口与本地数据契约。"""

    def test_shared_navigation_and_home_shortcuts(self):
        html = self.client.get("/").content.decode()
        self.assertIn('class="main-nav"', html)
        self.assertNotIn('id="resume"', html)
        for url in ("/lab/", "/admin/", "#course-summary"):
            self.assertEqual(html.count(f'href="{url}"'), 1, url)
        self.assertNotIn('href="/#courses"', html)
        for url in ("/", "/courses/", "/atlas/", "/notes/", "/lab/scope/", "/lab/", "/research/"):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200)
            nav = page.content.decode().split('<nav class="main-nav"', 1)[1].split("</nav>", 1)[0]
            for target in ("/", "/courses/", "/atlas/", "/lab/scope/", "/notes/", "/papers/", "/research/"):
                self.assertEqual(nav.count(f'href="{target}"'), 1)
            current = "/lab/scope/" if url == "/lab/" else url
            self.assertIn(f'href="{current}" aria-current="page"', nav)
            self.assertEqual(nav.count('aria-current="page"'), 1)

    def test_module_navigation(self):
        home = self.client.get("/")
        for name in ("atlas", "scope"):
            url = reverse(name)
            self.assertContains(home, f'href="{url}"')
            self.assertTemplateUsed(self.client.get(url), f"core/{name}.html")
        self.assertNotContains(home, 'id="instrument"')
        self.assertContains(self.client.get(reverse("scope")), 'id="instrument"')

    def test_reference_volume(self):
        import gzip
        import struct

        folder = Path(__file__).parent / "static" / "core"
        raw = (folder / "mni09a.nii.gz").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "421a10e872fd6cadae7f61d358dffbcc1795a497d61ee76c5dda2503e1a1e9e6")
        volume = gzip.decompress(raw)
        self.assertEqual(struct.unpack_from("<4h", volume, 40), (3, 197, 233, 189))
        self.assertEqual(len(volume), 352 + 197 * 233 * 189)
        self.assertEqual(struct.unpack_from("<12f", volume, 280),
                         (1, 0, 0, -98, 0, 1, 0, -134, 0, 0, 1, -72))
        self.assertIn("Louis Collins", (folder / "MNI-NOTICE.txt").read_text(encoding="utf-8"))
