"""课表导入：HTML 表格解析与接口去重。"""

from fastapi.testclient import TestClient

from app.services.course_import import parse_course_table

TIMETABLE_HTML = """<html><head><meta charset="utf-8"></head><body>
<table id="manualArrangeCourseTable">
  <tr>
    <th>节次/周次</th><th>星期一</th><th>星期二</th><th>星期三</th>
    <th>星期四</th><th>星期五</th><th>星期六</th><th>星期日</th>
  </tr>
  <tr>
    <td>第一节</td>
    <td rowspan="2">离散数学Ⅱ  卢晓珍<br>4-17周,C210(天目湖)<br>1624201</td>
    <td></td><td></td><td></td><td></td><td></td><td></td>
  </tr>
  <tr>
    <td>第二节</td><td></td><td></td><td></td><td></td><td></td><td></td>
  </tr>
  <tr>
    <td>午一节</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td>
  </tr>
  <tr>
    <td>午二节</td><td></td><td></td><td></td>
    <td>数据结构实验  赵星宇<br>11-16周,TA04-313(天目湖)<br>1624201</td>
    <td></td><td></td><td></td>
  </tr>
  <tr>
    <td>第七节</td>
    <td rowspan="2">离散数学Ⅱ  卢晓珍<br>9周,停课(明故宫)<br>1624201<br>
      离散数学Ⅱ  卢晓珍<br>4-8,11-17周,C210(天目湖)<br>1624201<br>
      离散数学Ⅱ  卢晓珍<br>19周,C206(天目湖)<br>1624201</td>
    <td></td><td></td><td></td><td></td><td></td><td></td>
  </tr>
  <tr>
    <td>第八节</td><td></td><td></td><td></td><td></td><td></td><td></td>
  </tr>
</table>
</body></html>"""


def _upload(client: TestClient, headers: dict, content: bytes | None = None):
    return client.post(
        "/api/courses/import",
        files={"file": ("课表.xls", content or TIMETABLE_HTML.encode("utf-8"), "application/vnd.ms-excel")},
        headers=headers,
    )


def test_parse_export_table():
    courses = parse_course_table(TIMETABLE_HTML.encode("utf-8"))
    assert len(courses) == 3

    monday = courses[0]
    assert (monday.name, monday.teacher) == ("离散数学Ⅱ", "卢晓珍")
    assert monday.weekday == 0
    assert (monday.start.hour, monday.start.minute) == (8, 0)
    assert (monday.end.hour, monday.end.minute) == (9, 45)
    assert (monday.weeks, monday.location, monday.campus) == ("4-17", "C210", "天目湖校区")

    # 午二节落在 13:10-14:00，不能丢
    lab = courses[2]
    assert (lab.name, lab.weekday) == ("数据结构实验", 3)
    assert (lab.start.hour, lab.start.minute, lab.end.hour, lab.end.minute) == (13, 10, 14, 0)

    # 同一门课多个周次合并，停课那条跳过
    merged = courses[1]
    assert (merged.start.hour, merged.end.hour) == (16, 18)
    assert merged.weeks == "4-8,11-17,19"
    assert merged.location == "C210、C206"


def test_import_courses_is_idempotent(client: TestClient, auth_headers: dict):
    first = _upload(client, auth_headers)
    assert first.status_code == 200, first.text
    assert first.json()["data"] == {"created": 3, "skipped": 0, "removed": 0, "total": 3}

    listed = client.get("/api/courses", headers=auth_headers).json()["data"]
    assert len(listed) == 3
    assert listed[0]["start_time"] == "08:00:00"

    again = _upload(client, auth_headers)
    assert again.status_code == 200, again.text
    assert again.json()["data"] == {"created": 0, "skipped": 3, "removed": 0, "total": 3}


def test_import_can_replace_existing_courses(client: TestClient, auth_headers: dict):
    client.post(
        "/api/courses",
        json={
            "name": "手工加的课",
            "weekday": 5,
            "start_time": "10:00:00",
            "end_time": "11:00:00",
        },
        headers=auth_headers,
    )
    resp = client.post(
        "/api/courses/import",
        files={"file": ("课表.xls", TIMETABLE_HTML.encode("utf-8"), "application/vnd.ms-excel")},
        data={"replace": "true"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"created": 3, "skipped": 0, "removed": 1, "total": 3}

    names = {row["name"] for row in client.get("/api/courses", headers=auth_headers).json()["data"]}
    assert "手工加的课" not in names


def test_import_rejects_binary_xls(client: TestClient, auth_headers: dict):
    # 真正的二进制 .xls 不解析，给出明确的提示
    resp = _upload(client, auth_headers, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    assert resp.status_code == 422
    assert ".xls" in resp.json()["message"]


def test_import_rejects_table_without_courses(client: TestClient, auth_headers: dict):
    empty = "<html><body><table><tr><td>节次</td><td>星期一</td></tr></table></body></html>"
    resp = _upload(client, auth_headers, empty.encode("utf-8"))
    assert resp.status_code == 422
    assert "没有解析到课程" in resp.json()["message"]
