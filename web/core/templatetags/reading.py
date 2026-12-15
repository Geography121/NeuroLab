"""阅读页只解析结构，所有文字交给模板自动转义。"""
import re

from django import template

register = template.Library()


@register.filter
def note_blocks(body, title):
    blocks = []
    separated = True
    for index, raw in enumerate(body.strip().splitlines()):
        line = raw.strip()
        if not line:
            separated = True
            continue
        if index == 0 and line == f"# {title}":
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            blocks.append(("h2" if len(heading[1]) <= 2 else "h3", heading[2]))
            separated = True
            continue
        match = re.match(r"^(?:([-*+])|[0-9]+[.)])\s+(.+)", line)
        kind = ("ul" if match[1] else "ol") if match else "p"
        if separated or blocks[-1][0] != kind:
            blocks.append((kind, []))
        blocks[-1][1].append(match[2] if match else line)
        separated = False
    return blocks


@register.filter
def paper_guide(doi):
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (doi or "").strip().lower())
    return {
        "10.1109/tnn.2003.820440": "izhikevich",
        "10.1113/jphysiol.1952.sp004764": "hh",
    }.get(value, "")
