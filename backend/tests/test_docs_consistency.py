# -*- coding: utf-8 -*-
"""文档一致性：Agent 面向的指引文档里引用的仓库内路径必须真实存在。

背景（P0-4）：SKILL.md §13 曾引用一个只存在于仓库外临时目录的
pagelayout.py，误导施工 Agent。本测试把"文档里的路径"钉在 CI 上。
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# (文档, 相对该文档目录解析路径的基准目录)
DOC_FILES = [
    REPO / "skills" / "manga-maker" / "SKILL.md",
    REPO / "AGENTS.md",
    REPO / "docs" / "USER_GUIDE.md",   # M2-T2: the human manual is pinned too
]

# 匹配反引号内的 repo 相对路径（backend/ frontend/ skills/ docs/ 开头）
_PATH_RE = re.compile(
    r"`((?:backend|frontend|skills|docs)/[A-Za-z0-9][A-Za-z0-9_./-]*)`"
)

# 允许是目录或文件的引用；这些前缀还可能是"前缀式"提及（如
# `backend/render/` 指整个目录），目录存在即通过。
def test_doc_referenced_repo_paths_exist():
    missing = []
    for doc in DOC_FILES:
        text = doc.read_text(encoding="utf-8")
        for raw in set(_PATH_RE.findall(text)):
            candidate = REPO / raw
            if candidate.exists():
                continue
            missing.append(f"{doc.name}: {raw}")
    assert not missing, "文档引用了不存在的仓库内路径:\n" + "\n".join(missing)


def test_pagelayout_reference_is_in_repo():
    """SKILL.md §13 的参考实现必须收录进仓库（历史上曾指向仓库外 tmp）。"""
    skill = (REPO / "skills" / "manga-maker" / "SKILL.md").read_text(encoding="utf-8")
    assert "backend/render/pagelayout.py" in skill
    assert (REPO / "backend" / "render" / "pagelayout.py").is_file()
