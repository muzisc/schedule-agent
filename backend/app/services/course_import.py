"""把教务系统导出的课程表 .xls 解析成课程列表。

这类 .xls 其实不是二进制 Excel，而是 GBK 编码的 HTML 表格（正方/教务系统常见导出），
所以用标准库 html.parser 就够，不必引入 xlrd、openpyxl。

表格结构：第一列是节次（第一节 … 第十一节，中间还有午一/午二节），
其余列是星期一 … 星期日；单元格用 rowspan 表示连上两节，
文本按「课程名 教师 / 周次,地点 / 班级」三行一组，一个格子可能堆多门课。

这里只做"读文件 → 结构化课程"的纯函数，落库与去重放在 api/courses.py。
"""

from __future__ import annotations

import html as html_lib
import re
import zlib
from dataclasses import dataclass
from datetime import time
from html.parser import HTMLParser

from app.services.weeks import parse_weeks

MAX_BYTES = 3 * 1024 * 1024

# 节次时间。1-10 节按课表给的作息；午一/午二和第十一节是导出里额外出现的小节，
# 按"第四节 12:00 下课、第五节 14:00 上课"之间的空档补齐，避免这类课被丢掉。
PERIOD_TIMES: dict[str, tuple[time, time]] = {
    "第一节": (time(8, 0), time(8, 50)),
    "第二节": (time(8, 55), time(9, 45)),
    "第三节": (time(10, 15), time(11, 5)),
    "第四节": (time(11, 10), time(12, 0)),
    "午一节": (time(12, 15), time(13, 5)),
    "午二节": (time(13, 10), time(14, 0)),
    "第五节": (time(14, 0), time(14, 50)),
    "第六节": (time(14, 55), time(15, 45)),
    "第七节": (time(16, 15), time(17, 5)),
    "第八节": (time(17, 10), time(18, 0)),
    "第九节": (time(18, 45), time(19, 35)),
    "第十节": (time(19, 40), time(20, 30)),
    "第十一节": (time(20, 35), time(21, 25)),
}

WEEKDAYS = {"星期一": 0, "星期二": 1, "星期三": 2, "星期四": 3, "星期五": 4, "星期六": 5, "星期日": 6}
CAMPUS_ALIASES = [("天目湖", "天目湖校区"), ("明故宫", "明故宫校区"), ("将军路", "将军路校区")]
COLOR_PALETTE = ["#409eff", "#67c23a", "#e6a23c", "#f56c6c", "#9b59b6", "#1abc9c", "#e67e22", "#909399"]

# 「周次,地点」这一行：周次里可能带逗号（4-8,11-17周），所以用非贪婪找到第一个"周"
_SCHEDULE_RE = re.compile(r"^(?P<weeks>.+?周)\s*(?:[,，]\s*(?P<location>.*))?$")


class CourseImportError(ValueError):
    """文件无法识别。message 会原样展示给用户。"""


@dataclass
class ParsedCourse:
    name: str
    teacher: str
    location: str
    campus: str
    weekday: int
    start: time
    end: time
    weeks: str


class _TimetableParser(HTMLParser):
    """收集第一层 <table> 的每一行、每个单元格的文本与跨行/跨列数。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[dict]]] = []
        self._depth = 0
        self._rows: list[list[dict]] | None = None
        self._row: list[dict] | None = None
        self._cell: dict | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._depth += 1
            if self._depth == 1:
                self._rows = []
            return
        if self._depth != 1:
            return
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            attr = dict(attrs)
            self._cell = {
                "rowspan": _positive_int(attr.get("rowspan")),
                "colspan": _positive_int(attr.get("colspan")),
            }
            self._text = []
        elif tag == "br" and self._cell is not None:
            self._text.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # <br/> 也要算一个换行
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "table":
            self._depth -= 1
            if self._depth == 0 and self._rows is not None:
                self.tables.append(self._rows)
                self._rows = None
            return
        if self._depth != 1:
            return
        if tag == "tr":
            if self._row is not None and self._rows is not None:
                self._rows.append(self._row)
            self._row = None
        elif tag in ("td", "th") and self._cell is not None:
            self._cell["text"] = html_lib.unescape("".join(self._text))
            if self._row is not None:
                self._row.append(self._cell)
            self._cell = None
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None and self._depth == 1:
            self._text.append(data)


def _positive_int(value: str | None) -> int:
    try:
        return max(1, int(value or 1))
    except (TypeError, ValueError):
        return 1


def _clean(text: str) -> str:
    """去掉 &nbsp; 和多余空白，保留换行（换行是课程块的分组依据）。"""
    text = text.replace("\xa0", " ").replace("\r", "\n")
    lines = [re.sub(r"[ \t\u3000]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _decode(data: bytes) -> str:
    if not data:
        raise CourseImportError("文件是空的，换一个导出的课表试试")
    if len(data) > MAX_BYTES:
        raise CourseImportError(f"文件太大了（上限 {MAX_BYTES // 1024 // 1024} MB）")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")

    # 教务系统导出一般是 GBK，但也可能是 UTF-8；先看 <meta charset>，再依次尝试
    head = data[:2048].decode("ascii", "ignore").lower()
    declared = re.search(r"charset\s*=\s*[\"']?([a-z0-9_-]+)", head)
    encodings: list[str] = []
    if declared:
        encodings.append({"gbk": "gb18030", "gb2312": "gb18030"}.get(declared.group(1), declared.group(1)))
    encodings += ["utf-8", "gb18030"]
    for encoding in dict.fromkeys(encodings):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    raise CourseImportError("读不出文件内容，请确认是教务系统导出的 .xls")


def _pick_timetable(tables: list[list[list[dict]]]) -> list[list[dict]]:
    for rows in tables:
        if not rows:
            continue
        header = " ".join(cell["text"] for cell in rows[0])
        if "星期一" in header:
            return rows
    raise CourseImportError("没找到课程表：请上传教务系统导出的 .xls（HTML 表格）")


def _expand(rows: list[list[dict]]) -> tuple[dict[tuple[int, int], str], list[tuple[int, int, dict]]]:
    """把 rowspan/colspan 展开成坐标网格，返回 (格子文本表, 每个原始格子的位置)。"""
    occupied: set[tuple[int, int]] = set()
    grid: dict[tuple[int, int], str] = {}
    placed: list[tuple[int, int, dict]] = []

    for row_index, row in enumerate(rows):
        column = 0
        for cell in row:
            while (row_index, column) in occupied:
                column += 1
            placed.append((row_index, column, cell))
            for dr in range(cell["rowspan"]):
                for dc in range(cell["colspan"]):
                    grid[(row_index + dr, column + dc)] = cell["text"]
                    occupied.add((row_index + dr, column + dc))
            column += cell["colspan"]
    return grid, placed


def _compact_weeks(numbers: set[int]) -> str:
    """{4..8, 11..17} → '4-8,11-17'。"""
    if not numbers:
        return ""
    ordered = sorted(numbers)
    ranges: list[tuple[int, int]] = []
    start = previous = ordered[0]
    for value in ordered[1:]:
        if value == previous + 1:
            previous = value
            continue
        ranges.append((start, previous))
        start = previous = value
    ranges.append((start, previous))
    return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in ranges)


def _split_head(line: str) -> tuple[str, str]:
    """「数字电路与逻辑设计Ⅱ 周玉斐」→ (课程名, 教师)。"""
    tokens = line.split()
    if len(tokens) == 1:
        return tokens[0], ""
    return " ".join(tokens[:-1]).strip(), tokens[-1].strip()


def _extract_campus(location: str) -> str:
    for alias, full_name in CAMPUS_ALIASES:
        if alias in location:
            return full_name
    return ""


def _strip_campus(location: str) -> str:
    location = re.sub(r"[（(]\s*(天目湖|明故宫|将军路)(?:校区)?\s*[）)]", "", location)
    return location.strip(" ，,、")


def _parse_cell(text: str) -> list[tuple[str, str, str, str]]:
    """一个格子可能有多门课，每门课三行：课程名 教师 / 周次,地点 / 班级。"""
    lines = [line for line in _clean(text).split("\n") if line]
    blocks: list[tuple[str, str, str, str]] = []
    index = 0
    while index + 1 < len(lines):
        schedule = _SCHEDULE_RE.match(lines[index + 1])
        if not schedule:
            index += 1
            continue
        name, teacher = _split_head(lines[index])
        weeks = schedule.group("weeks").strip()
        location = (schedule.group("location") or "").strip()
        if name and "停课" not in location:
            blocks.append((name, teacher, weeks, location))
        # 跳过本门课后面的班级行；它后面才是下一门课
        index += 2
    return blocks


def _merge(blocks: list[ParsedCourse]) -> list[ParsedCourse]:
    """同一门课在同一时段出现多次（不同周次）时合并成一条，周次取并集。"""
    merged: dict[tuple, dict] = {}
    for block in blocks:
        key = (block.name, block.teacher, block.weekday, block.start, block.end)
        item = merged.setdefault(
            key,
            {"locations": [], "campuses": [], "weeks": set(), "raw_weeks": []},
        )
        if block.location and block.location not in item["locations"]:
            item["locations"].append(block.location)
        if block.campus and block.campus not in item["campuses"]:
            item["campuses"].append(block.campus)
        numbers = parse_weeks(block.weeks)
        if numbers:
            item["weeks"].update(numbers)
        elif block.weeks:
            item["raw_weeks"].append(block.weeks.replace("周", ""))

    courses: list[ParsedCourse] = []
    for (name, teacher, weekday, start, end), item in merged.items():
        weeks = _compact_weeks(item["weeks"])
        if item["raw_weeks"]:
            weeks = ",".join(dict.fromkeys(item["raw_weeks"])) or weeks
        if not weeks:
            weeks = "1-16"
        courses.append(
            ParsedCourse(
                name=name[:100],
                teacher=teacher[:50],
                location="、".join(item["locations"])[:100],
                campus="、".join(item["campuses"])[:30],
                weekday=weekday,
                start=start,
                end=end,
                weeks=weeks[:50],
            )
        )
    courses.sort(key=lambda c: (c.weekday, c.start, c.name))
    return courses


def color_for(name: str) -> str:
    """按课程名选一个稳定颜色，避免整张课表全是一个蓝。"""
    return COLOR_PALETTE[zlib.crc32(name.encode("utf-8")) % len(COLOR_PALETTE)]


def parse_course_table(data: bytes) -> list[ParsedCourse]:
    """解析导出文件，返回去重合并后的课程。解析不出来会抛 CourseImportError。"""
    text = _decode(data)
    if "<table" not in text.lower():
        raise CourseImportError("这个文件不像教务系统导出的 .xls（应为 HTML 表格）")

    parser = _TimetableParser()
    parser.feed(text)
    parser.close()

    rows = _pick_timetable(parser.tables)
    grid, placed = _expand(rows)

    weekday_of_column = {
        column: WEEKDAYS[name]
        for row_index, column, cell in placed
        if row_index == 0
        for name in WEEKDAYS
        if name in cell["text"]
    }

    blocks: list[ParsedCourse] = []
    for row_index, column, cell in placed:
        if row_index == 0 or column not in weekday_of_column:
            continue
        labels = [_clean(grid.get((rr, 0), "")) for rr in range(row_index, row_index + cell["rowspan"])]
        if not labels or any(label not in PERIOD_TIMES for label in labels):
            continue
        starts = [PERIOD_TIMES[label][0] for label in labels]
        ends = [PERIOD_TIMES[label][1] for label in labels]
        for name, teacher, weeks, location in _parse_cell(cell["text"]):
            blocks.append(
                ParsedCourse(
                    name=name[:100],
                    teacher=teacher[:50],
                    location=_strip_campus(location)[:100],
                    campus=_extract_campus(location),
                    weekday=weekday_of_column[column],
                    start=min(starts),
                    end=max(ends),
                    weeks=weeks[:50],
                )
            )

    if not blocks:
        raise CourseImportError("没有解析到课程，请检查文件是不是本学期的课表")

    # 同一份课表里通常只出现一个校区；没写校区的实验室等，用这个校区补上
    campuses = {block.campus for block in blocks if block.campus}
    fallback = campuses.pop() if len(campuses) == 1 else ""
    for block in blocks:
        block.campus = block.campus or fallback

    return _merge(blocks)
