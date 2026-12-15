import re
from html import unescape

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Resource
from .course_views import link


class CoursesTests(TestCase):
    @override_settings(NEUROLAB_RESEARCH_ENABLED=True)
    def test_question_sources(self):
        course = Resource.objects.create(title="原课程", url="https://example.org/")
        lesson = Resource.objects.create(title="原章节", url="https://example.org/1",
                                         type="lesson", parent_resource=course)
        page = self.client.get(reverse("courses"))
        urls = re.findall(r'href="([^"]+\?kind=course[^"]+)"', page.content.decode())
        course_url, lesson_url = map(unescape, urls)
        for url, target in [(course_url, course), (lesson_url, lesson)]:
            form = self.client.get(url)
            self.assertContains(form, "已完成 0/1 章")
            source = form.context["source"]
            self.assertEqual(link(source), f"/courses/?expand={course.pk}#{target.type}-{target.pk}")
            self.assertContains(self.client.get(link(source)), "<details open>")
        Resource.objects.filter(pk=lesson.pk).update(title="新章节", status="done")
        self.assertEqual(source["lesson_title"], "原章节")
        self.assertEqual(source["completed"], 0)
        self.assertTrue(link(source))
        other = Resource.objects.create(title="其他课程", url="https://example.org/2")
        Resource.objects.filter(pk=lesson.pk).update(parent_resource=other)
        self.assertFalse(link(source))
        self.assertEqual(self.client.get(lesson_url).status_code, 400)
        Resource.objects.filter(pk=course.pk).update(url="https://example.org/3")
        self.assertEqual(self.client.get(course_url).status_code, 400)
        self.assertEqual(self.client.get(course_url + "&course=" + "9"*30).status_code, 400)
        with self.settings(NEUROLAB_RESEARCH_ENABLED=False):
            self.assertNotContains(self.client.get(reverse("courses")), "kind=course")

    def test_empty_catalog_keeps_local_path(self):
        page = self.client.get(reverse("courses"))
        self.assertTemplateUsed(page, "core/courses.html")
        self.assertContains(page, "尚未收录课程")
        for anchor in ("lif-derivative", "lif-tau", "lif-entry", "lif-paper", "window-study"):
            self.assertContains(page, reverse("scope") + "#" + anchor)

    def test_catalog_order_and_progress(self):
        course = Resource.objects.create(title="正在读", url="https://example.org/", status="doing")
        for number in range(7):
            Resource.objects.create(title=f"课程{number}", url=f"https://example.org/{number}")
        for status in ("done", "todo"):
            Resource.objects.create(
                title=f"章节{status}", url=f"https://example.org/{status}",
                type="lesson", parent_resource=course, status=status,
            )
        page = self.client.get(reverse("courses"))
        self.assertEqual(page.context["courses"][0], course)
        self.assertContains(page, 'class="course-card"', count=8)
        self.assertContains(page, "已完成 1/2 章")
        self.assertContains(page, 'href="https://example.org/done" target="_blank"')
        self.assertContains(page, "尚未收录章节", count=7)
