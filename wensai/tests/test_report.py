import io
from docx import Document
from app.report import build_report_docx

def test_report_docx_builds():
    task = {"result": {"review": {"summary": "总体尚可", "dimensions": [{"id": "innovation", "score": 7, "rationale": "有新意"}]},
                       "total_score": 78},
            "issues": [{"id": "1", "title": "缺少对照组", "severity": "high", "category": "methodology",
                        "evidence": "所有实验只测量一次", "standard": "需有对照",
                        "suggestion": "增加对照组", "decision": "accepted",
                        "location": {"page": 3, "paragraph": 12}}]}
    blob = build_report_docx({"name": "测试论文.docx"}, task)
    doc = Document(io.BytesIO(blob))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "测试论文.docx" in text and "缺少对照组" in text and "78" in text
    assert len(doc.tables) >= 1
