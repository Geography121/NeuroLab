"""按时间合并原话、操作和当前关联，关联时间取最近一次确认或更正。"""
from heapq import merge

from django import template

register = template.Library()


@register.simple_tag
def research_timeline(entries, events, links):
    thoughts = ({"at": entry.created_at, "entry": entry} for entry in entries)
    records = ({"at": item["link"].updated_at, "record": item} for item in links)
    return merge(thoughts, events, records, key=lambda row: row["at"], reverse=True)
