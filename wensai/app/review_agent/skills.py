"""Three built-in, versioned review skills. B remains the authority for scoring criteria."""
from collections import Counter
from dataclasses import dataclass
import re
import sqlite3
import threading

from .models import ChunkReview, ReviewError


@dataclass(frozen=True)
class Skill:
    id: str
    version: int
    material_type: str
    allowed_formats: tuple[str, ...]
    steps: tuple[str, ...]
    dimension_ids: tuple[str, ...]


WRITTEN = ("docx", "pdf", "txt", "markdown")
SKILLS = {
    "academic_paper": Skill("academic-paper-review", 1, "academic_paper", WRITTEN, (
        "找出研究问题，与既有方案比较并判断新增贡献。",
        "核对方法、样本、对照、采样范围及可复现信息。",
        "把数据和结论一一对应；检查引用和表达规范，不推断实际字体或页边距。",
    ), ("innovation", "methodology", "evidence", "writing_norms")),
    "competition_proposal": Skill("competition-proposal-review", 1, "competition_proposal", WRITTEN, (
        "核对目标面向谁、如何验证、与现有方案有什么差异。",
        "对照方案、进度、责任人、交付物与验收节点。",
        "核对预算分项、资源缺口与风险应对；只把对应届次规则作为参考。",
    ), ("objective", "solution", "schedule", "budget", "resources", "risk")),
    "ppt_defense": Skill("ppt-defense-review", 1, "ppt_defense", ("pptx",), (
        "按幻灯片顺序看问题、方案和数据能否串成清晰讲述；检查章节是否齐全：背景、目标、方案、验证、团队、计划。",
        "标题是否写成结论句而不是话题标签；每页是否只讲一个观点；同一页是否堆了两条以上主线。",
        "观察文字密度和视觉优先级：整页文字是否超过约 120 字、是否存在纯文字页、关键数据是否被埋没。",
        "字号层级是否分明（标题明显大于正文）、配色是否克制（不超过三种主色）、是否有统一的版式母题。",
        "只有确实收到图片时才评价对应图像的可见表现；没有图片证据时只评文字与结构，不猜字号或版式。",
        "从明确的限时或讲述线索判断节奏；没有证据时不猜演讲时长。",
    ), ("logic", "density", "hierarchy", "readability", "pacing")),
}
RATING = "0–2：证据显示严重缺陷；3–5：主要环节缺失；6–8：基本成立且有明确改进处；9–10：证据充分。没有直接证据时省略该维度。"


def select_skill(profile, file_format):
    item = SKILLS.get(profile["material_type"])
    if not item or tuple(d["id"] for d in profile["dimensions"]) != item.dimension_ids:
        raise ReviewError("profile_incompatible", "该 profile 的维度与当前 Skill 不兼容。")
    if file_format not in item.allowed_formats:
        raise ReviewError("material_mismatch", "文件类型与所选评审 Skill 不匹配。")
    return item


def describe_skill(skill, profile):
    return {"id": skill.id, "version": skill.version, "material_type": skill.material_type,
            "inputs": ["approved_text", "separately_approved_PPT_images", "profile.dimensions", "retrieved_reference_notes"],
            "steps": list(skill.steps), "scoring": RATING, "criterion_ids": list(skill.dimension_ids),
            "citations": "只引用本段 ref；文字引用连续原句，图片引用对象并把 quote 填 null。",
            "standards": profile["dimensions"], "chunk_output_schema": ChunkReview.model_json_schema(),
            "merged_review_schema": profile["output_schema"]}


_INDEX: dict = {"key": None, "conn": None}
_INDEX_LOCK = threading.Lock()


def _body(item) -> str:
    """索引文本：只包含公开元数据与概述，不含用户材料。"""
    if item["kind"] == "official_reference":
        parts = [item["competition"], item["source"]["title"], item.get("note", "")]
    else:
        case = item["case"]
        parts = [item["competition"], case.get("assessment_standard", ""),
                 case.get("revision_suggestion", ""), item.get("note", "")]
    return " ".join(part for part in parts if part)


def _index(items):
    """按条目集合构建内存 FTS5 索引（trigram，适配中文）。"""
    key = tuple(sorted(item["id"] for item in items))
    with _INDEX_LOCK:
        if _INDEX["key"] == key:
            return _INDEX["conn"]
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE kb USING fts5(id UNINDEXED, body, tokenize='trigram')")
        for item in items:
            conn.execute("INSERT INTO kb(id, body) VALUES (?, ?)", (item["id"], _body(item)))
        _INDEX.update(key=key, conn=conn)
        return conn


def _query_grams(text, size=3, limit=24):
    flat = re.sub(r"\s+", "", text.casefold())
    counts = Counter(flat[i:i + size] for i in range(max(0, len(flat) - size + 1)))
    return [gram for gram, _ in counts.most_common(limit) if gram.strip()]


def retrieve(items, profile, approved_text, *, max_items=3):
    """先按材料类型与维度过滤，再用 FTS5(bm25) 排序；无命中时退回维度权重。"""
    priorities = {d["id"]: d["weight"] for d in profile["dimensions"]}
    candidates = []
    for item in items:
        if profile["material_type"] not in item["material_types"]:
            continue
        if item["kind"] not in {"official_reference", "instructional_case"}:
            continue
        matching = sorted(set(item["dimensions"]) & priorities.keys())
        if not matching:
            continue
        candidates.append((item, matching))
    if not candidates:
        return []

    ranks: dict[str, float] = {}
    grams = _query_grams(approved_text)
    if grams:
        try:
            conn = _index([item for item, _ in candidates])
            query = " OR ".join('"' + gram.replace('"', "") + '"' for gram in grams)
            rows = conn.execute(
                "SELECT id, bm25(kb) AS score FROM kb WHERE kb MATCH ? ORDER BY score LIMIT 100", (query,)
            ).fetchall()
            ranks = {row[0]: row[1] for row in rows}
        except sqlite3.Error:
            ranks = {}

    def sort_key(pair):
        item, matching = pair
        bm25 = ranks.get(item["id"])
        # bm25 越小越相关；无命中排在命中之后，再按维度权重降序
        return (0 if bm25 is not None else 1, bm25 if bm25 is not None else 0.0,
                -sum(priorities[m] for m in matching), item["id"])

    result = []
    for item, matching in sorted(candidates, key=sort_key)[:max_items]:
        if item["kind"] == "official_reference":
            note = item.get("note", "")
        else:
            note = item["case"].get("assessment_standard", "") + " 教学改法：" + item["case"].get("revision_suggestion", "")
        result.append({"id": item["id"], "competition": item["competition"], "year": item["year"],
                       "kind": item["kind"], "dimensions": matching, "note": note[:400]})
    return result



