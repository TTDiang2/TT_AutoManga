# -*- coding: utf-8 -*-
"""构图预设库（D-3）：panel.composition → 注入 prompt 的关系/镜头块。

纯数据 + 注入钩子，零外部依赖。`data/compositions.json`（gitignored）存在
时覆盖内置默认——与 character_templates 同一个模式。注入顺序：
style → location → shot → composition → characters（agent._prepare_generation）。
"""
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core.config import DATA_DIR

_FILE = DATA_DIR / "compositions.json"

# person_count 1-3；tags 给 danbooru 系模型（关系 tag 要显式，见 SKILL §4），
# prose 给自然语言模型。两人及以上的预设必须带关系 tag——单人优先的分镜
# 系统 prompt 不会主动生成"两人面对面"这类关系。
DEFAULT_COMPOSITIONS: List[Dict[str, Any]] = [
    # ---- 单人 ----
    {"id": "solo-portrait", "name": "Solo portrait", "nameZh": "单人半身像",
     "person_count": 1, "tags": "solo, portrait, upper body",
     "prose": "单人半身像构图，人物居中，背景简洁。"},
    {"id": "solo-closeup", "name": "Solo close-up", "nameZh": "单人面部特写",
     "person_count": 1, "tags": "solo, close-up, face focus",
     "prose": "单人面部特写，五官与情绪细节清晰。"},
    {"id": "solo-wide", "name": "Solo wide", "nameZh": "单人全景",
     "person_count": 1, "tags": "solo, wide shot, full body, scenic",
     "prose": "单人全身远景，人物嵌在完整环境里，留出大量负空间。"},
    {"id": "solo-back-view", "name": "Back view", "nameZh": "背面视角",
     "person_count": 1, "tags": "solo, from behind, back turned",
     "prose": "人物背对镜头，面向前方的场景。"},
    {"id": "solo-profile", "name": "Profile view", "nameZh": "侧面剪影",
     "person_count": 1, "tags": "solo, profile, side view",
     "prose": "人物侧面构图，鼻线清晰。"},
    {"id": "solo-low-angle", "name": "Low angle", "nameZh": "仰视",
     "person_count": 1, "tags": "solo, from below, dynamic angle",
     "prose": "低角度仰视人物，强调体量与压迫感。"},
    {"id": "solo-high-angle", "name": "High angle", "nameZh": "俯视",
     "person_count": 1, "tags": "solo, from above, looking down",
     "prose": "高角度俯视人物，强调渺小或脆弱。"},
    {"id": "solo-silhouette", "name": "Silhouette", "nameZh": "逆光剪影",
     "person_count": 1, "tags": "solo, silhouette, backlighting",
     "prose": "逆光剪影构图，人物只剩轮廓。"},
    {"id": "solo-action-run", "name": "Running", "nameZh": "奔跑",
     "person_count": 1, "tags": "solo, running, motion blur, dynamic pose",
     "prose": "人物奔跑中，动感线与运动模糊强调速度。"},
    {"id": "solo-action-fall", "name": "Falling", "nameZh": "坠落/跌倒",
     "person_count": 1, "tags": "solo, falling, dynamic angle",
     "prose": "人物坠落或跌倒的瞬间，倾斜构图。"},
    {"id": "solo-sitting", "name": "Sitting alone", "nameZh": "独坐",
     "person_count": 1, "tags": "solo, sitting, quiet atmosphere",
     "prose": "人物独坐，环境安静，情绪内敛。"},
    {"id": "solo-walking", "name": "Walking", "nameZh": "独行",
     "person_count": 1, "tags": "solo, walking, environment focus",
     "prose": "人物独行于环境中，环境占主导。"},

    # ---- 两人 ----
    {"id": "duo-face-to-face", "name": "Face to face", "nameZh": "面对面",
     "person_count": 2,
     "tags": "facing each other, eye contact, two people",
     "prose": "两人面对面站立，视线相接，中景。"},
    {"id": "duo-side-by-side", "name": "Side by side", "nameZh": "并肩",
     "person_count": 2,
     "tags": "standing side by side, shoulder to shoulder",
     "prose": "两人并肩站立或行走，朝向相同。"},
    {"id": "duo-back-to-back", "name": "Back to back", "nameZh": "背靠背",
     "person_count": 2,
     "tags": "back to back, opposing directions",
     "prose": "两人背靠背，各自面向相反方向。"},
    {"id": "duo-over-shoulder", "name": "Over the shoulder", "nameZh": "过肩",
     "person_count": 2,
     "tags": "over-the-shoulder shot, one facing camera",
     "prose": "过肩构图：前景一人的肩背，对面一人正脸面向镜头。"},
    {"id": "duo-table-talk", "name": "At a table", "nameZh": "隔桌对坐",
     "person_count": 2,
     "tags": "sitting at a table, facing each other, indoor",
     "prose": "两人隔桌对坐交谈，桌面在画面下方形成稳定基线。"},
    {"id": "duo-chase", "name": "Chase", "nameZh": "追逐",
     "person_count": 2,
     "tags": "one chasing the other, from behind, motion blur",
     "prose": "一人在前逃跑、一人在后追逐，纵深强烈。"},
    {"id": "duo-embrace", "name": "Embrace", "nameZh": "相拥",
     "person_count": 2,
     "tags": "embracing, hug, close distance",
     "prose": "两人相拥，身体贴近，情绪浓烈。"},
    {"id": "duo-confrontation", "name": "Confrontation", "nameZh": "对峙",
     "person_count": 2,
     "tags": "facing off, tense stance, dramatic tension",
     "prose": "两人对峙，重心压低，张力拉满。"},
    {"id": "duo-carry", "name": "Princess carry", "nameZh": "公主抱",
     "person_count": 2,
     "tags": "princess carry, one carrying the other",
     "prose": "一人抱起另一人。"},
    {"id": "duo-whisper", "name": "Whisper", "nameZh": "耳语",
     "person_count": 2,
     "tags": "one whispering into another's ear, heads close",
     "prose": "一人凑近另一人耳边低语，两人头部贴近。"},
    {"id": "duo-stand-over", "name": "Standing over", "nameZh": "立者与坐者",
     "person_count": 2,
     "tags": "one standing, one sitting, height difference, looking down",
     "prose": "一人站立俯视，一人坐着仰视，权力关系清晰。"},
    {"id": "duo-hug-from-behind", "name": "Hug from behind", "nameZh": "背后环抱",
     "person_count": 2,
     "tags": "hug from behind, one facing camera, one facing away",
     "prose": "一人从背后环抱另一人，前者面向镜头。"},
    {"id": "duo-reach", "name": "Reaching hand", "nameZh": "伸手相向",
     "person_count": 2,
     "tags": "one reaching out a hand toward the other",
     "prose": "一人向另一人伸出手，两人之间有距离感。"},
    {"id": "duo-wide", "name": "Duo wide", "nameZh": "双人远景",
     "person_count": 2,
     "tags": "wide shot, both fully visible, scenery focus",
     "prose": "两人同框远景，两人都完整可见，环境主导。"},
    {"id": "duo-height-contrast", "name": "Kneel and stand", "nameZh": "跪与立",
     "person_count": 2,
     "tags": "one kneeling, one standing above, power imbalance",
     "prose": "一人跪地，一人立于其前，垂直落差强烈。"},

    # ---- 三人及以上 ----
    {"id": "trio-line", "name": "Trio in a row", "nameZh": "三人一字",
     "person_count": 3,
     "tags": "standing in a row, side by side",
     "prose": "三人一字排开，各自表情清晰可辨。"},
    {"id": "trio-triangle", "name": "Trio triangle", "nameZh": "三人三角",
     "person_count": 3,
     "tags": "in triangular arrangement, depth",
     "prose": "三人呈三角站位，前后层次分明。"},
    {"id": "trio-two-talk-one-watch", "name": "Two talk, one watches",
     "nameZh": "两谈一观",
     "person_count": 3,
     "tags": "talking in front, one watching from behind, focus on the watcher",
     "prose": "前景两人交谈，第三人落在后方独自注视。"},
    {"id": "trio-meeting", "name": "Around a table", "nameZh": "围桌三人",
     "person_count": 3,
     "tags": "around a table, indoor, discussion",
     "prose": "三人围桌而坐，商谈气氛。"},
    {"id": "trio-walk", "name": "Walking together", "nameZh": "三人同行",
     "person_count": 3,
     "tags": "walking together, casual",
     "prose": "三人并肩同行，日常松弛。"},
    {"id": "trio-vantage", "name": "Looking down at one", "nameZh": "俯瞰一人",
     "person_count": 3,
     "tags": "looking down from above, one below looking up",
     "prose": "两人居高俯瞰，一人居下仰视。"},
    {"id": "crowd-focus", "name": "One in a crowd", "nameZh": "人海独行",
     "person_count": 1,
     "tags": "crowd in background, depth of field, blurred background figures",
     "prose": "人群中的一人清晰对焦，周围人群虚化。"},
    {"id": "crowd-panorama", "name": "Crowd panorama", "nameZh": "人群全景",
     "person_count": 3,
     "tags": "crowd, wide establishing shot",
     "prose": "多人 crowd 全景，交代场面规模，无单一主角对焦。"},
]


def load_compositions() -> List[Dict[str, Any]]:
    """User file (data/compositions.json) overrides the built-in defaults;
    falls back to defaults on unreadable/invalid content."""
    if _FILE.exists():
        try:
            with open(_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return data
        except Exception as e:
            logging.getLogger(__name__).warning(
                "compositions.json unreadable (%s); using built-ins", e)
    return DEFAULT_COMPOSITIONS


def get_composition(comp_id: str) -> Optional[Dict[str, Any]]:
    comp_id = (comp_id or "").strip().lower()
    for c in load_compositions():
        if (c.get("id") or "").strip().lower() == comp_id:
            return c
    return None


def composition_block(comp: Dict[str, Any], tags_format: bool) -> str:
    """The prompt block for one preset — danbooru tags or Chinese prose."""
    return (comp.get("tags") or "").strip() if tags_format \
        else (comp.get("prose") or "").strip()
