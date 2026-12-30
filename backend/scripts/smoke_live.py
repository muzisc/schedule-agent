"""真实模型冒烟测试：验证 Key、提示词和 JSON 契约都能跑通。

用法（在 backend 目录下）：
    python scripts/smoke_live.py

它会：登录 demo → 切到真实模型 → 生成一份计划 → 打印耗时、token 和解释。
如果没有配置 Key，会自动降级到 mock，并提示原因。
"""

import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402


def main() -> None:
    print(f"LLM 模式（.env）：{settings.llm_mode}，Key 已配置：{bool(settings.effective_llm_api_key)}")

    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "demo", "password": "123456"}
    ).json()
    if login["code"] != 0:
        raise SystemExit("演示账号不存在，请先运行 python scripts/init_db.py")

    token = login["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/demo/mock-mode", json={"enabled": False}, headers=headers)
    status = client.get("/api/demo/status", headers=headers).json()["data"]
    print(f"当前模式：{status['mode']}，模型：{status['model']}")

    goal = "下周三前把课设需求文档写完，每天最多两小时，周五要去天目湖做实验"
    started = time.perf_counter()
    resp = client.post(
        "/api/plans/generate", json={"goal": goal, "horizon_days": 7}, headers=headers
    )
    elapsed = time.perf_counter() - started

    body = resp.json()
    if body["code"] != 0:
        raise SystemExit(f"生成失败：{body['message']}")

    data = body["data"]
    print(f"\n用时 {elapsed:.1f}s，模式 {data['mode']}，token {data['tokens']}")
    print(f"共 {len(data['items'])} 条安排，冲突 {data['metrics']['conflict_count']} 个")
    for item in data["items"][:8]:
        print(f"  {item['start'][:16].replace('T', ' ')}  {item['title']}")
    print(f"\n解释：{data['explanation']}")
    if data["warnings"]:
        print("提醒：" + "；".join(data["warnings"][:3]))
    if data["citations"]:
        print("引用：" + "；".join(data["citations"][:3]))

    run = client.get(f"/api/runs/{data['run_id']}", headers=headers).json()["data"]
    print("\n步骤耗时：")
    for step in run["steps"]:
        print(f"  {step['seq']}. {step['agent']:<10} {step['latency_ms']:>5}ms  {step['summary'][:40]}")

    if data["mode"] != "live":
        print("\n注意：这次没有走真实模型（Key 缺失或自动降级），输出仅供参考。")

    # 恢复 mock 设置，避免影响后续演示
    client.post("/api/demo/mock-mode", json={"enabled": None}, headers=headers)


if __name__ == "__main__":
    main()
