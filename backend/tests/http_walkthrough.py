"""通过真实 HTTP 接口走查 AA 批量预检与样本量核对全链路（服务需已在 8022 运行）。"""
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8022/api"


def call(method: str, path: str, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode())


def create(module, values):
    return call("POST", f"/{module}", {"values": values})


def main():
    # 1. 两个实验（创建后由通用骨架置为首个状态，这里直接准备分组与预检）
    for code in ("EXP-A", "EXP-B"):
        create("exp_design", {"实验编码": code, "实验名称": code, "分组策略": "双组",
                              "流量比例": "0.5", "假设指标": "x"})
    # 2. 各 10 个有效分组样本
    for code in ("EXP-A", "EXP-B"):
        for i in range(1, 11):
            create("variant_assign", {
                "分配批次": f"VA-{code}", "用户标识": f"{code[-1]}-U{i:02d}",
                "实验编码": code, "分组名称": "对照组" if i <= 5 else "实验组",
                "分配时间": "2026-11-20",
            })
    # 3. 两条待检验预检 A=0.9, B=0.5
    id_a = create("aa_check", {"检验编码": "AA-A", "实验编码": "EXP-A",
                               "检验窗口": "窗口1", "检验结论": "", "P值分布": "0.9"})["entry"]["id"]
    id_b = create("aa_check", {"检验编码": "AA-B", "实验编码": "EXP-B",
                               "检验窗口": "窗口1", "检验结论": "", "P值分布": "0.5"})["entry"]["id"]
    print("created AA ids:", id_a, id_b)

    # 4. 批量提交（带批次号，模拟超时后可重试）
    job = call("POST", "/aa_check/batch-runs", {"entry_ids": [id_a, id_b], "batch_no": "HTTP-BATCH-1"})
    print("batch:", job["message"])
    assert job["extra"]["passed_count"] == 1, job
    assert job["extra"]["skewed_count"] == 1, job
    results = {r["id"]: r for r in job["extra"]["results"]}
    voucher_b = results[id_b]["voucher"]
    print("B voucher:", voucher_b, "| A verdict:", results[id_a]["verdict"])
    assert results[id_a]["passed"] is False and results[id_b]["passed"] is True

    # 5. 同批次号重试（幂等，通过数仍 1）
    retry = call("POST", "/aa_check/batch-runs", {"entry_ids": [id_a, id_b], "batch_no": "HTTP-BATCH-1"})
    print("retry:", retry["message"], "| replayed =", retry["extra"]["replayed"])
    assert retry["extra"]["passed_count"] == 1 and retry["extra"]["replayed"] is True

    # 6. 恢复查看批次
    recovered = call("GET", "/aa_check/batch-runs/HTTP-BATCH-1")
    print("recover entry_ids:", recovered["extra"]["entry_ids"])
    assert recovered["extra"]["entry_ids"] == [id_a, id_b]

    # 7. 重跑 B（0.82），新轮独立
    rr = call("POST", f"/aa_check/{id_b}/rerun", {"p_dist": "0.82"})
    id_b2 = rr["extra"]["entry_id"]
    print("rerun:", rr["message"])
    r2 = call("POST", f"/aa_check/{id_b2}/actions", {"action": "执行AA检验"})
    print("round2:", r2["message"], "| status =", r2["entry"]["status"])
    assert r2["entry"]["status"] == "未通过"
    assert not r2["entry"].get("核对凭证")

    # 8. 回执丢失补办：待办存在时补办只恢复不新建；待办真正丢失的补办由服务层测试覆盖
    existing = call("GET", "/sample_ratio?size=200")["items"]
    todo = next(r for r in existing if r.get("核对凭证") == voucher_b)
    print("todo created by batch:", todo["核对批次"], todo["status"])
    reissue = call("POST", "/sample_ratio/reissue", {"voucher": voucher_b})
    print("reissue:", reissue["message"], reissue["extra"])
    assert reissue["extra"]["created"] is False  # 待办还在：只恢复不新建
    assert reissue["extra"]["ratio_id"] == todo["id"]
    # 无法识别的凭证不能补办
    try:
        bad = call("POST", "/sample_ratio/reissue", {"voucher": "SRV-NOPE-0"})
        assert bad["ok"] is False
    except urllib.error.HTTPError:
        pass

    # 9. 凭原凭证办理核对
    done = call("POST", "/sample_ratio/voucher-check", {"voucher": voucher_b})
    print("voucher check:", done["message"], done["extra"])
    assert done["extra"]["actual_ratio"] == 0.5
    # 幂等
    done2 = call("POST", "/sample_ratio/voucher-check", {"voucher": voucher_b})
    assert done2["extra"]["replayed"] is True

    # 10. 快照回查
    snap = call("GET", f"/sample_ratio/snapshot/{voucher_b}")
    assert snap["extra"]["采用预检"]["检验轮次"] == "1"
    assert len(snap["extra"]["采用分组快照"]) == 10
    print("snapshot adopted round:", snap["extra"]["采用预检"]["检验轮次"],
          "| groups:", len(snap["extra"]["采用分组快照"]))

    # 11. 更正一人组别
    va_rows = call("GET", "/variant_assign?size=200")["items"]
    target = next(r for r in va_rows if r["用户标识"] == "B-U01")
    moved = call("POST", f"/variant_assign/{target['id']}/reassign",
                 {"new_group": "实验组", "reason": "复查样本更正"})
    print("reassign:", moved["message"])

    # 12. 分组差异复扫 + 复核
    rescan = call("POST", "/sample_ratio/group-diff/rescan", {"voucher": voucher_b})
    print("rescan:", rescan["message"])
    diffs = rescan["extra"]["diffs"]
    assert len(diffs) == 1 and diffs[0]["用户标识"] == "B-U01"
    review = call("POST", "/sample_ratio/group-diff/review",
                  {"diff_id": diffs[0]["diff_id"], "remark": "确认换组"})
    print("review:", review["message"])
    # 原批次仍可查，快照保留旧组
    snap2 = call("GET", f"/sample_ratio/snapshot/{voucher_b}")
    old = next(u for u in snap2["extra"]["采用分组快照"] if u["用户标识"] == "B-U01")
    assert old["分组名称"] == "对照组"
    assert snap2["extra"]["status"] == "已核对"
    print("ALL HTTP CHECKS PASSED")


if __name__ == "__main__":
    main()
