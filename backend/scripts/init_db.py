"""建库 + 建表 + 导入演示数据。

用法（在 backend 目录下）：
    python scripts/init_db.py            # 建表并导入演示数据
    python scripts/init_db.py --no-seed  # 只建表

create_all 用于创建缺少的表，不会自动迁移已有表结构。
已有库还会单独检查计划版本唯一索引。
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.engine import URL, make_url  # noqa: E402

import app.models  # noqa: E402,F401  导入即注册所有表
from app.core.config import settings  # noqa: E402
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from seeds.demo_data import seed_demo  # noqa: E402


def ensure_plan_version_index(bind):
    """create_all 不会更新旧表。只追加唯一索引，重复版本交由维护者核对。"""
    inspector = inspect(bind)
    keys = inspector.get_unique_constraints("plans")
    keys.extend(idx for idx in inspector.get_indexes("plans") if idx["unique"])
    if any(key["column_names"] == ["user_id", "version"] for key in keys):
        return
    with bind.begin() as conn:
        duplicate = conn.execute(text(
            "SELECT user_id, version FROM plans GROUP BY user_id, version "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )).first()
        if duplicate:
            raise SystemExit(
                f"发现重复计划版本 user_id={duplicate[0]}, version={duplicate[1]}，"
                "请先核对历史数据。未修改计划。"
            )
        conn.execute(text("CREATE UNIQUE INDEX uq_plan_user_version ON plans (user_id, version)"))


def ensure_database_exists() -> None:
    """MySQL 上库不存在时先建库；SQLite 不需要这一步。"""
    if settings.is_sqlite:
        return

    url = make_url(settings.database_url)
    db_name = url.database
    if not db_name:
        raise SystemExit("DATABASE_URL 里没有数据库名")

    # 不带库名连上去，才能 CREATE DATABASE
    server_engine = create_engine(
        URL.create(
            drivername=url.drivername,
            username=url.username,
            password=url.password,
            host=url.host,
            port=url.port,
        )
    )
    with server_engine.connect() as conn:
        conn.execute(
            text(f"CREATE DATABASE IF NOT EXISTS `{db_name}` DEFAULT CHARSET utf8mb4")
        )
        conn.commit()
    server_engine.dispose()
    print(f"[1/3] 数据库 {db_name} 已就绪")


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化数据库")
    parser.add_argument("--no-seed", action="store_true", help="不导入演示数据")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="先删掉所有表再重建（会清空数据，演示前重来一遍很方便）",
    )
    args = parser.parse_args()

    print(f"目标数据库：{make_url(settings.database_url)}")
    ensure_database_exists()

    if args.reset:
        Base.metadata.drop_all(bind=engine)
        print("      · 已删除旧表")

    Base.metadata.create_all(bind=engine)
    ensure_plan_version_index(engine)
    print(f"[2/3] 已创建 {len(Base.metadata.tables)} 张表")

    if args.no_seed:
        print("[3/3] 跳过演示数据")
        return

    with SessionLocal() as db:
        result = seed_demo(db)
    if result.get("created"):
        print(f"[3/3] 演示账号：{result['username']} / {result['password']}")
        print(
            f"      课程 {result['courses']} 门，校车 {result['buses']} 班，"
            f"日程 {result['events']} 条，待办 {result['tasks']} 条"
        )
    else:
        print("[3/3] 演示数据已存在，跳过")


if __name__ == "__main__":
    main()
