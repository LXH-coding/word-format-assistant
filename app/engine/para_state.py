from __future__ import annotations

from typing import Any, Protocol, TypedDict


class ParagraphInfo(TypedDict, total=False):
    """plan.build_plan_items 唯一消费的段落状态结构。

    公共键（两个 adapter 均提供）：
    - para_index: 1 起始的段落序号
    - text: 段落文本（不含结尾段落标记）
    - style_name: 段落样式名（内置样式可能已归一化为中文名）
    - in_table: 是否位于表格内
    - current: 当前格式状态字典
    - citation_superscript: 可选；仅当文本含引用时出现
    - keyword_label_info: 可选；仅当文本以关键词标签开头且可读取标签格式时出现
    """

    para_index: int
    text: str
    style_name: str
    in_table: bool
    current: dict[str, Any]
    citation_superscript: bool
    keyword_label_info: dict[str, Any]


class ParagraphStateReader(Protocol):
    """段落状态读取 interface；COM 与 OOXML 各有一个 adapter 实现。"""

    def read(self) -> list[ParagraphInfo]: ...


# ---------------------------------------------------------------------------
# 读数口径约定（刻意保持两个 adapter 的差异，不要统一；统一会改变
# values_equal() 的比较结果，进而改变将改清单）
# ---------------------------------------------------------------------------
#
# COM adapter：app/com/doc.py::ComParagraphStateReader（底层 read_para_state / collect_para_infos）
# - current 各键独立 try/except，读取异常一律写 None：
#   font_cn / font_en / align / line_spacing / first_line_chars / hanging_chars /
#   left_chars / right_chars / space_before_pt / space_after_pt / space_before_lines /
#   space_after_lines / page_break_before / outline_level。
# - size_pt：读取异常或值不在 (0, 1000) 区间为 None，否则 round(2)。
# - bold：仅当 Font.Bold in (-1, 0, 1, True, False) 时为 bool，否则 None。
# - left_cm / hanging_cm：读取异常或绝对值 >= 100000（Word 的“无缩进”哨兵）为 None。
# - auto_number：仅当 preset_roles["reference_item"]["numbering"] 为 dict 且该段处于
#   参考文献区时二次补读；无编号/读取异常为 None，否则为 ListString 归一化或编号格式串。
# - citation_superscript：仅当 citations.superscript 为真且文本命中引用时写入
#   info 与 current；任一引用片段字体读取异常按 False 处理。
# - keyword_label_info：仅当文本以关键词标签开头且子区间读取成功时写入；
#   size_pt 非法为 None，bold 非标准值为 None，label_chars 为标签字符数。
#
# OOXML adapter：app/engine/apply_file.py::OoxmlParagraphStateReader（底层 _read_paragraph_info）
# - font_cn / font_en / size_pt：同段多个 run 取值不一致时为 None；否则取统一值。
# - bold：恒为 bool（缺省 False），不会产生 None。
# - align / line_spacing / first_line_chars / hanging_chars / left_chars / right_chars /
#   left_cm / hanging_cm / space_before_pt / space_after_pt / outline_level：由
#   PARA_DEFAULTS + 样式链 + 直接格式合并得到，恒有值（缺省用默认值），不产生 None。
# - space_before_lines / space_after_lines / page_break_before：仅在文档显式声明时出现。
# - auto_number：由 word/numbering.xml 解析；存在 numPr/numId 时写入编号格式串，
#   未在 numbering.xml 中命中时写入 "numId=<n>"；无编号时不出现该键。
# - citation_superscript：仅当文本含引用时写入；无引用时不出现该键。
# - keyword_label_info：仅当文本以关键词标签开头且读到标签字号时写入；
#   size_pt 为标签区间平均字号，bold 为 bool。
