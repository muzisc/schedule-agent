"""校车时刻表：数量、时长、周末/创新港/天目湖覆盖。"""

from collections import Counter

from app.core.constants import CAMPUS_INNOVATION
from seeds.demo_data import _buses


def test_bus_schedule_matches_timetable():
    rows = _buses()
    assert len(rows) == 101

    groups = Counter((row.route, row.weekday_mask) for row in rows)
    assert groups[("明故宫→将军路", "12345")] == 28
    assert groups[("将军路→明故宫", "12345")] == 27
    assert groups[("周末·明故宫→将军路", "67")] == 11
    assert groups[("周末·将军路→明故宫", "67")] == 11
    assert groups[("创新港通勤", "12345")] == 4
    assert groups[("天目湖班车", "12345")] == 16
    assert groups[("天目湖班车", "67")] == 4

    short = [row for row in rows if "天目湖" not in row.route and "创新港" not in row.route]
    assert {row.duration_min for row in short} == {30}
    assert {row.duration_min for row in rows if row.route == "天目湖班车"} == {80}
    assert any(row.from_campus == CAMPUS_INNOVATION for row in rows)

    # 同一线路、同一时刻只保留一条（07:00 / 16:00 的多班合并成一条 note）
    keys = [
        (row.route, row.from_campus, row.to_campus, row.depart_at, row.weekday_mask)
        for row in rows
    ]
    assert len(keys) == len(set(keys))
    assert all(len(row.note) <= 200 for row in rows)
    assert any("2 辆" in row.note for row in rows)
