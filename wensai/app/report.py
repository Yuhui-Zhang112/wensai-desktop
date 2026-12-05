"""生成 Word 版评审报告：总分、维度、问题清单与处理结果。"""
from __future__ import annotations

import io
from datetime import datetime, timezone

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BODY, HEAD = "宋体", "黑体"
ACCENT = RGBColor(0x1F, 0x3B, 0x63)
GREY = RGBColor(0x60, 0x60, 0x60)
SEVERITY = {"high": "高", "medium": "中", "low": "低"}
DECISION = {"pending": "未处理", "accepted": "已接受", "rejected": "已拒绝"}


def _font(run, name=BODY, size=None, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size: run.font.size = Pt(size)
    if bold is not None: run.bold = bold
    if color: run.font.color.rgb = color


def _heading(doc, text, level=1):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14 if level == 1 else 10)
    p.paragraph_format.space_after = Pt(6)
    _font(p.add_run(text), HEAD, 15 if level == 1 else 12, True, ACCENT)


def _location(loc: dict) -> str:
    parts = []
    if loc.get("page"): parts.append(f"第 {loc['page']} 页")
    if loc.get("slide"): parts.append(f"第 {loc['slide']} 页幻灯片")
    if loc.get("paragraph") is not None: parts.append(f"第 {loc['paragraph']} 段")
    return "，".join(parts) or "—"


def build_report_docx(material: dict, task: dict | None) -> bytes:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)

    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p.add_run(f"{material.get('name', '材料')} · 智能评审报告"), HEAD, 18, True, ACCENT)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p.add_run(f"生成时间：{datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')}"), BODY, 9, color=GREY)

    result = (task or {}).get("result") or {}
    review = result.get("review") or {}
    issues = (task or {}).get("issues") or []

    _heading(doc, "一、总体结论")
    total = result.get("total_score")
    body = review.get("summary") or "本次评审未返回总体结论。"
    doc.add_paragraph().add_run("")
    p = doc.add_paragraph(); _font(p.add_run(f"综合得分：{total if total is not None else '证据不足，暂不计总分'}"))
    doc.add_paragraph().add_run("")
    p = doc.add_paragraph(); _font(p.add_run(body))

    dims = review.get("dimensions") or []
    if dims:
        _heading(doc, "二、维度评分")
        table = doc.add_table(rows=1, cols=3); table.style = "Table Grid"; table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, text in enumerate(["评审维度", "得分（0–10）", "说明"]):
            cell = table.rows[0].cells[i]; cell.text = ""
            _font(cell.paragraphs[0].add_run(text), HEAD, 9, True)
        for d in dims:
            cells = table.add_row().cells
            for i, value in enumerate([d.get("id", ""), "证据不足" if d.get("score") is None else str(d.get("score")),
                                        (d.get("rationale") or "")[:120]]):
                cells[i].text = ""
                _font(cells[i].paragraphs[0].add_run(value), BODY, 9)

    _heading(doc, "三、问题清单")
    if not issues:
        doc.add_paragraph().add_run("本次未返回问题。").font.size = Pt(10)
    else:
        for index, issue in enumerate(issues, 1):
            p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(8)
            _font(p.add_run(f"{index}. [{SEVERITY.get(issue.get('severity'), issue.get('severity'))}] {issue.get('title', '')}"), HEAD, 10.5, True)
            loc = _location((issue.get("location") or {}))
            p = doc.add_paragraph(); _font(p.add_run(f"位置：{loc}　维度：{issue.get('category', '')}　处理：{DECISION.get(issue.get('decision', 'pending'), '')}"), BODY, 9, color=GREY)
            p = doc.add_paragraph(); _font(p.add_run("证据："), BODY, 9, True); _font(p.add_run((issue.get("evidence") or "")[:300]), BODY, 9)
            p = doc.add_paragraph(); _font(p.add_run("标准："), BODY, 9, True); _font(p.add_run((issue.get("standard") or "")[:200]), BODY, 9)
            p = doc.add_paragraph(); _font(p.add_run("建议："), BODY, 9, True); _font(p.add_run((issue.get("suggestion") or "")[:400]), BODY, 9)

    _heading(doc, "四、说明")
    note = ("本报告由问赛本地评审系统生成。使用离线 Mock 时结果为固定示例，不代表真实模型结论；"
            "引用证据均来自提交材料原文，未对原文件做任何修改。")
    p = doc.add_paragraph(); _font(p.add_run(note), BODY, 8.5, color=GREY)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
