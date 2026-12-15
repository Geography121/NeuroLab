"""保存原话和选择继续位置均需主动提交。"""
from uuid import UUID, uuid4

from django import forms
from django.core import signing
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .journal_models import JournalEntry, ResearchFocus
from .research_models import ResearchQuestion


class JournalForm(forms.Form):
    thought = forms.CharField(label="我的思考", strip=False, max_length=12000,
                              widget=forms.Textarea(attrs={"rows": 4}))
    next_step = forms.CharField(label="下次从这里继续（可选）", strip=False,
                                required=False, max_length=500)

    def clean_thought(self):
        value = self.cleaned_data["thought"]
        if not value.strip():
            raise forms.ValidationError("请写下自己的想法，或直接离开。")
        return value


def ticket(node, mode):
    return signing.dumps([str(node.pk), mode, str(uuid4())], salt="journal")


def journal_context(node):
    return dict(journal_entries=node.journal.all(), journal_form=JournalForm(),
                journal_ticket=ticket(node, "write"), focus_ticket=ticket(node, "focus"))


def resume_context():
    focus = ResearchFocus.objects.select_related("question").order_by("-pk").first()
    if not focus:
        return dict(open_questions=ResearchQuestion.objects.order_by("-created_at")[:3])
    from .link_views import experiment_rows
    from .research_views import source_link
    node = focus.question
    links = node.experiment_links.order_by("-updated_at", "-pk")
    pair = node.source.get("kind") == "grid" and node.source.get("reference")
    rows = experiment_rows(links if pair else links[:2])
    matches = {}
    if pair:
        from .templatetags.grid_evidence import match_grid_runs
        matches = match_grid_runs(node.source, rows)
    return dict(resume_node=node, resume_entry=node.journal.first(),
                resume_source=source_link(node.source),
                resume_runs=rows[:2], resume_pair=pair, resume_matches=matches)


@never_cache
@require_POST
def save(request, pk):
    from .research_views import require_research
    require_research(request)
    node = get_object_or_404(ResearchQuestion, pk=pk)
    token = request.POST.get("ticket", "")
    try:
        target, mode, identifier = signing.loads(token, salt="journal")
    except signing.BadSignature:
        return HttpResponseBadRequest("提交凭证无效，请重新打开问题。")
    if target != str(pk) or mode not in {"write", "focus"}:
        raise Http404
    submission = UUID(identifier)
    form = JournalForm(request.POST) if mode == "write" else None
    message = ""
    if form is None or form.is_valid():
        try:
            with transaction.atomic():
                focus, fresh = ResearchFocus.objects.get_or_create(
                    submission=submission, defaults={"question": node})
                if focus.question_id != pk:
                    raise Http404
                if form is not None:
                    if fresh:
                        JournalEntry.objects.create(pk=submission, question=node, **form.cleaned_data)
                    elif not node.journal.filter(pk=submission, **form.cleaned_data).exists():
                        message = "同一表单已有另一条记录。本次未保存，请重新打开问题后另写一条。"
        except DatabaseError:
            message = "未能保存，请稍后重试。"
        if not message:
            return redirect(reverse("research:detail", args=[pk]) + "#journal")
    return render(request, "research/journal_retry.html", dict(
        question=node, journal_form=form, journal_ticket=token, journal_error=message),
        status=503 if message else 400)
