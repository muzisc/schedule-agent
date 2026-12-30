"""课程表：每周重复的硬约束。"""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.common import get_owned
from app.core.db import get_db
from app.core.errors import AppError
from app.core.responses import ok
from app.core.security import get_current_user
from app.models.course import Course
from app.models.user import User
from app.schemas.course import CourseIn, CourseOut
from app.services.course_import import CourseImportError, color_for, parse_course_table

router = APIRouter(prefix="/courses", tags=["课程"])


@router.get("", summary="我的课程表")
def list_courses(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Course).where(Course.user_id == user.id).order_by(Course.weekday, Course.start_time)
    ).all()
    return ok([CourseOut.model_validate(r).model_dump() for r in rows])


@router.post("/import", summary="导入教务系统课表")
async def import_courses(
    file: UploadFile = File(..., description="教务系统导出的 .xls"),
    replace: bool = Form(default=False, description="先清空已有课程再导入"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = await file.read()
    try:
        parsed = parse_course_table(data)
    except CourseImportError as exc:
        raise AppError(str(exc), code=1412, http_status=422) from exc

    existing = {
        (row.name, row.weekday, row.start_time, row.end_time)
        for row in db.scalars(select(Course).where(Course.user_id == user.id)).all()
    }
    removed = 0
    if replace:
        removed = len(existing)
        db.execute(delete(Course).where(Course.user_id == user.id))
        existing.clear()

    created = 0
    for item in parsed:
        key = (item.name, item.weekday, item.start, item.end)
        if key in existing:
            continue
        db.add(
            Course(
                user_id=user.id,
                name=item.name,
                teacher=item.teacher,
                location=item.location,
                campus=item.campus,
                weekday=item.weekday,
                start_time=item.start,
                end_time=item.end,
                weeks=item.weeks,
                week_type="all",
                color=color_for(item.name),
            )
        )
        existing.add(key)
        created += 1
    db.commit()

    skipped = len(parsed) - created
    if created:
        message = f"导入完成：新增 {created} 门课程"
        if skipped:
            message += f"，跳过 {skipped} 门已有的"
        if removed:
            message += f"，清空 {removed} 门旧课程"
    else:
        message = f"这些课程已经在课表里了（{skipped} 门），没有重复添加"
    return ok(
        {"created": created, "skipped": skipped, "removed": removed, "total": len(parsed)},
        message=message,
    )


@router.post("", summary="新增课程")
def create_course(
    body: CourseIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = Course(user_id=user.id, **body.model_dump())
    db.add(course)
    db.commit()
    db.refresh(course)
    return ok(CourseOut.model_validate(course).model_dump(), message="已添加")


@router.put("/{course_id}", summary="修改课程")
def update_course(
    course_id: int,
    body: CourseIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = get_owned(db, Course, course_id, user.id, "课程")
    for field, value in body.model_dump().items():
        setattr(course, field, value)
    db.commit()
    db.refresh(course)
    return ok(CourseOut.model_validate(course).model_dump(), message="已保存")


@router.delete("/{course_id}", summary="删除课程")
def delete_course(
    course_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = get_owned(db, Course, course_id, user.id, "课程")
    db.delete(course)
    db.commit()
    return ok(None, message="已删除")
