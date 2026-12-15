"""NeuroLab 核心数据模型（A2 主题与资源；A3 笔记索引；A5 Zotero 缓存）。

设计依据：NeuroLab_v02_Plan.md §3.2。
笔记正文永远保存在 vault/notes 的 Markdown 文件里；NoteIndex 只记录
扫描得到的元数据，属于可重建的索引，不是正文的第二份权威副本。
Zotero 的论文、PDF 与批注始终以 Zotero 为唯一主库；本模块的
ZoteroItem / ZoteroCacheState 只保存可重建的只读缓存，不复制附件。
"""

from urllib.parse import quote, urlsplit
from .research_models import ResearchQuestion
from .journal_models import JournalEntry, ResearchFocus
from .activity_models import ResearchActivity
from .link_models import ExperimentLink

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models
from django.utils import timezone


def validate_http_url(value):
    """只允许 http / https 链接，挡掉 javascript:、ftp: 等协议。"""
    URLValidator(schemes=["http", "https"])(value)


class Topic(models.Model):
    """神经科学主题，可组成树状层级（如「神经生理学 → 动作电位」）。"""

    slug = models.SlugField(
        "英文短名",
        max_length=100,
        unique=True,
        help_text="只能使用英文字母、数字和连字符，例如 action-potential。",
    )
    name = models.CharField("中文名", max_length=100)
    description = models.TextField("说明", blank=True)
    parent = models.ForeignKey(
        "self",
        verbose_name="上级主题",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        help_text="可选。用于建立主题之间的从属关系。",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "主题"
        verbose_name_plural = "主题"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Resource(models.Model):
    """课程、章节、论文链接、数据集、工具或模型的统一条目。"""

    class Type(models.TextChoices):
        COURSE = "course", "课程"
        LESSON = "lesson", "章节"
        PAPER_LINK = "paper-link", "论文链接"
        DATASET = "dataset", "数据集"
        TOOL = "tool", "工具"
        MODEL = "model", "模型"

    class Status(models.TextChoices):
        TODO = "todo", "未开始"
        DOING = "doing", "学习中"
        DONE = "done", "已完成"

    type = models.CharField(
        "类型", max_length=20, choices=Type.choices, default=Type.COURSE
    )
    title = models.CharField("名称", max_length=200)
    url = models.URLField(
        "链接",
        max_length=500,
        validators=[validate_http_url],
        help_text="官方页面地址，必须以 http:// 或 https:// 开头。",
    )
    topic = models.ForeignKey(
        Topic,
        verbose_name="主题",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="resources",
    )
    parent_resource = models.ForeignKey(
        "self",
        verbose_name="所属课程",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="children",
        limit_choices_to={"type": "course"},
        help_text="只有「章节」需要填写，且必须选择一门课程。",
    )
    status = models.CharField(
        "学习状态", max_length=10, choices=Status.choices, default=Status.TODO
    )
    source_key = models.CharField(
        "来源标识",
        max_length=200,
        blank=True,
        help_text="DOI 或 Zotero item key，留给 A5 使用，可留空。",
    )
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "资源"
        verbose_name_plural = "资源"
        ordering = ["type", "title"]

    def __str__(self):
        return self.title

    def clean(self):
        """保证「章节」一定挂在一门「课程」下面，其他类型不允许挂父级。"""
        super().clean()
        if self.type == self.Type.LESSON:
            if not self.parent_resource_id:
                raise ValidationError({"parent_resource": "章节必须指定所属课程。"})
            if self.parent_resource.type != self.Type.COURSE:
                raise ValidationError({"parent_resource": "所属资源必须是一门课程。"})
        elif self.parent_resource_id:
            raise ValidationError({"parent_resource": "只有章节才能指定所属课程。"})

    @property
    def lesson_total(self):
        """章节总数（仅对课程有意义）。"""
        return self.children.count()

    @property
    def lesson_done(self):
        """已完成章节数。"""
        return self.children.filter(status=self.Status.DONE).count()

    @property
    def progress_label(self):
        """形如「2/5 章」；没有章节时返回空字符串，页面不显示进度。"""
        total = self.lesson_total
        if not total:
            return ""
        return f"{self.lesson_done}/{total} 章"


class NoteIndex(models.Model):
    """Markdown 笔记的元数据索引（可重建缓存，不保存正文）。

    正文始终以 ``vault/notes`` 下的 Markdown 文件为准；本表由
    ``core.notes.rebuild_index()`` 扫描生成，删除后重新扫描即可恢复。
    """

    class Kind(models.TextChoices):
        LEARNING = "learning", "学习笔记"
        QUESTION = "question", "研究问题"
        EXPERIMENT = "experiment", "实验记录"
        REPORT = "report", "研究报告"

    class Provenance(models.TextChoices):
        HUMAN = "human", "人工撰写"
        AI = "ai", "AI 生成"
        AI_EDITED = "ai-edited", "AI 生成后人工修改"

    note_id = models.CharField(
        "笔记 ID",
        max_length=100,
        unique=True,
        help_text="来自 Markdown frontmatter 的 id；缺失时按相对路径自动生成。",
    )
    relative_path = models.CharField(
        "相对路径",
        max_length=500,
        unique=True,
        help_text="相对 vault/notes 的路径，统一使用 / 分隔。",
    )
    title = models.CharField("标题", max_length=200)
    topics = models.ManyToManyField(
        Topic,
        verbose_name="主题",
        related_name="notes",
        blank=True,
        help_text="对应 frontmatter 的 topics；尚未录入的主题会被跳过并告警。",
    )
    kind = models.CharField(
        "笔记类型", max_length=20, choices=Kind.choices, default=Kind.LEARNING
    )
    provenance = models.CharField(
        "来源",
        max_length=20,
        choices=Provenance.choices,
        default=Provenance.HUMAN,
    )
    updated_at = models.DateTimeField(
        "文件修改时间", help_text="取 Markdown 文件的修改时间，用于列表排序。"
    )
    indexed_at = models.DateTimeField("索引时间", auto_now=True)

    class Meta:
        verbose_name = "笔记索引"
        verbose_name_plural = "笔记索引"
        ordering = ["-updated_at", "-id"]

    def __str__(self):
        return self.title

    @property
    def topic_names(self):
        """模板用的主题名列表。"""
        return [topic.name for topic in self.topics.all()]


# Zotero itemType 的中文显示名；未列出的类型直接显示原始英文名。
ZOTERO_TYPE_LABELS = {
    "journalArticle": "期刊论文",
    "magazineArticle": "杂志文章",
    "newspaperArticle": "报纸文章",
    "conferencePaper": "会议论文",
    "book": "图书",
    "bookSection": "图书章节",
    "thesis": "学位论文",
    "report": "报告",
    "preprint": "预印本",
    "manuscript": "手稿",
    "webpage": "网页",
    "blogPost": "博客文章",
    "forumPost": "论坛帖",
    "encyclopediaArticle": "百科条目",
    "dataset": "数据集",
    "software": "软件",
    "computerProgram": "程序",
    "presentation": "演示",
    "document": "文档",
    "patent": "专利",
    "map": "地图",
    "artwork": "艺术作品",
    "film": "影片",
    "videoRecording": "视频",
    "audioRecording": "音频",
    "podcast": "播客",
    "interview": "访谈",
    "letter": "信件",
    "email": "邮件",
    "instantMessage": "即时消息",
}


class ZoteroItem(models.Model):
    """Zotero 文献条目的只读缓存（可整表重建）。

    Zotero 仍是论文、PDF 与批注的唯一主库；本表只保存从 Local API 读取的
    基础元数据，不含附件、笔记、批注或摘要，也不保存任何 Zotero 写操作。
    ``ZoteroCacheState.server_id`` 决定整张缓存属于哪一个 Zotero 资料库。
    """

    item_key = models.CharField(
        "Zotero 条目 key",
        max_length=32,
        unique=True,
        help_text="Zotero item key，统一存为大写。",
    )
    item_type = models.CharField("条目类型", max_length=64)
    title = models.CharField("标题", max_length=500)
    creators = models.TextField("作者", blank=True)
    year = models.PositiveSmallIntegerField("年份", null=True, blank=True)
    doi = models.CharField("DOI", max_length=255, blank=True)
    url = models.TextField("条目链接", blank=True)
    synced_at = models.DateTimeField("同步时间", default=timezone.now)

    class Meta:
        verbose_name = "Zotero 文献缓存"
        verbose_name_plural = "Zotero 文献缓存"
        ordering = ["-year", "title", "item_key"]

    def __str__(self):
        return self.title

    @property
    def type_label(self):
        """把 Zotero 的 itemType 转成可读中文；未知类型原样显示。"""
        return ZOTERO_TYPE_LABELS.get(self.item_type, self.item_type or "未知类型")

    @property
    def doi_url(self):
        """生成安全的 DOI 链接；不是 http/https 的输入一律不生成。"""
        value = (self.doi or "").strip()
        if not value:
            return ""
        if value.lower().startswith(("http://", "https://")):
            try:
                parts = urlsplit(value)
            except ValueError:
                return ""
            if parts.scheme in {"http", "https"} and parts.hostname:
                return value
            return ""
        return "https://doi.org/" + quote(value, safe="/:;()[]<>._-")

    @property
    def safe_url(self):
        """只输出 http/https 链接，挡住异常数据中的危险协议。"""
        value = (self.url or "").strip()
        if not value:
            return ""
        try:
            parts = urlsplit(value)
        except ValueError:
            return ""
        if parts.scheme in {"http", "https"} and parts.hostname:
            return value
        return ""


class ZoteroCacheState(models.Model):
    """当前 Zotero 缓存归属（单行状态，代码固定使用主键 1）。

    只记录最近一次成功同步的 Zotero Server ID 与 API 版本；如果探测到的
    Server ID 改变，页面会隔离旧缓存，同步成功后再整体替换。
    """

    server_id = models.CharField("Zotero Server ID", max_length=64)
    api_version = models.CharField("Local API 版本", max_length=16, blank=True)
    synced_at = models.DateTimeField("最近成功同步", null=True, blank=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "Zotero 缓存归属"
        verbose_name_plural = "Zotero 缓存归属"

    def __str__(self):
        return self.server_id or "尚未同步"


