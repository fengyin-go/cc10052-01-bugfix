"""AA预检 + 样本量核对 全链路场景测试（可直接运行的脚本，不依赖 pytest）。

复现任务描述的完整剧情：
1. A、B 各 10 个样本；A 的 P 值分布 0.9（偏斜），B 的 0.5（均匀）；
2. 多选一次批量提交，逐条判定、通过总数真实统计，失败不计为通过；
3. B 的核对登记回执丢失，凭凭证补办原轮次，不新建重复批次；
4. B 新一轮预检 0.82 独立成记录，原结论保留；新轮不通过不放行；
5. 超时后用同一批次号重试原批量作业，通过数仍为 1，核对只生成一次；
6. 凭原凭证办理 B 的核对，固化采用的预检轮次与分组快照；
7. 复查样本更正一人组别，复扫生成一条分组差异并据此提出复核，原批次仍可查。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import SERVICES
from app.store import store

aa = SERVICES["aa_check"]
sr = SERVICES["sample_ratio"]
va = SERVICES["variant_assign"]

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  PASS  {name}")
    else:
        FAILS.append(f"{name} {detail}")
        print(f"  FAIL  {name} {detail}")


def reset_store() -> None:
    store._tables = {}  # 场景测试使用干净的内存仓库
    for table in ("exp_design", "variant_assign", "aa_check", "sample_ratio",
                  "segment_slice", "conclusion_review", "anomaly_metric"):
        store.rows(table)


def seed() -> dict[str, int]:
    # 两个实验，均待审批（AA 结论会写回）
    exp_rows = store.rows("exp_design")
    for code in ("EXP-A", "EXP-B"):
        exp_rows.append({
            "id": len(exp_rows) + 1, "status": "待审批", "pending": True, "abnormal": False,
            "实验编码": code, "实验名称": code, "分组策略": "双组均分",
            "流量比例": "0.5", "假设指标": "转化率",
        })
    # 各 10 个有效分组样本：5 对照组 + 5 实验组
    va_rows = store.rows("variant_assign")
    for code in ("EXP-A", "EXP-B"):
        for i in range(1, 11):
            group = "对照组" if i <= 5 else "实验组"
            va_rows.append({
                "id": len(va_rows) + 1, "status": "已分配", "pending": True, "abnormal": False,
                "分配批次": f"VA-{code}", "用户标识": f"{code[-1]}-U{i:02d}",
                "实验编码": code, "分组名称": group, "分配时间": "2026-11-20",
            })
    # 两条待检验预检：A=0.9 偏斜，B=0.5 均匀
    aa_rows = store.rows("aa_check")
    aa_rows.append({
        "id": 1, "status": "待检验", "pending": True, "abnormal": False,
        "检验编码": "AA-A", "实验编码": "EXP-A", "检验窗口": "窗口-1",
        "检验结论": "", "P值分布": "0.9", "检验轮次": "1",
    })
    aa_rows.append({
        "id": 2, "status": "待检验", "pending": True, "abnormal": False,
        "检验编码": "AA-B", "实验编码": "EXP-B", "检验窗口": "窗口-1",
        "检验结论": "", "P值分布": "0.5", "检验轮次": "1",
    })
    return {"A": 1, "B": 2}


def main() -> int:
    reset_store()
    ids = seed()
    id_a, id_b = ids["A"], ids["B"]

    print("[1] 批量提交 A(0.9) + B(0.5)，一次提交逐条处理")
    job1 = aa.batch_run_pending([id_a, id_b], batch_no="BATCH-1")
    extra1 = job1["extra"]
    check("批量接口成功", job1["ok"] is True)
    check("处理 2 条", extra1["total"] == 2, str(extra1["total"]))
    check("通过总数=1（仅 B）", extra1["passed_count"] == 1, str(extra1["passed_count"]))
    check("偏斜单独统计=1（A）", extra1["skewed_count"] == 1, str(extra1["skewed_count"]))
    check("样本不足=0", extra1["insufficient_count"] == 0)
    by_id = {r["id"]: r for r in extra1["results"]}
    check("A 判定为 P值分布偏斜且未通过",
          by_id[id_a]["verdict"] == "P值分布偏斜" and by_id[id_a]["passed"] is False)
    check("B 判定为通过", by_id[id_b]["verdict"] == "通过" and by_id[id_b]["passed"] is True)
    check("A 状态落为未通过", store.find("aa_check", id_a)["status"] == "未通过")
    check("B 状态落为已通过", store.find("aa_check", id_b)["status"] == "已通过")
    voucher_b = by_id[id_b]["voucher"]
    check("B 拿到样本核对凭证", bool(voucher_b) and voucher_b == f"SRV-EXP-B-AA{id_b}")
    check("A 无凭证（不可核对）", by_id[id_a]["voucher"] is None)

    ratio_rows = store.rows("sample_ratio")
    check("只为 B 生成 1 条核对待办", len(ratio_rows) == 1, str(len(ratio_rows)))
    todo_b = ratio_rows[0]
    check("待办绑定 B 的凭证", todo_b["核对凭证"] == voucher_b and todo_b["实验编码"] == "EXP-B")
    check("待办绑定来源预检ID", todo_b["来源预检ID"] == id_b)
    check("待办状态待核对", todo_b["status"] == "待核对")
    check("实验设计层 A 被阻断",
          next(r for r in store.rows("exp_design") if r["实验编码"] == "EXP-A")["AA预检"] == "未通过")
    check("实验设计层 B 放行",
          next(r for r in store.rows("exp_design") if r["实验编码"] == "EXP-B")["AA预检"] == "已通过")

    print("[2] 登记回执丢失：删除待办行，保留 AA 凭证，随后补办原轮次")
    store.rows("sample_ratio").clear()
    check("丢失后无 B 待办", not [r for r in store.rows("sample_ratio") if r.get("核对凭证") == voucher_b])
    reissue = sr.reissue_todo(voucher_b)
    check("补办成功", reissue["ok"] is True, reissue["message"])
    check("补办为新建（原待办确实丢了）", reissue["extra"]["created"] is True)
    reissued = store.rows("sample_ratio")[0]
    check("补办批次号与原轮次一致", reissued["核对批次"] == todo_b["核对批次"])
    check("补办仍绑定同一凭证与预检", reissued["核对凭证"] == voucher_b and reissued["来源预检ID"] == id_b)
    again = sr.reissue_todo(voucher_b)
    check("再次补办不新建（幂等恢复）", again["ok"] is True and again["extra"]["created"] is False)
    check("核对批次仍只有 1 条", len(store.rows("sample_ratio")) == 1)
    check("伪造凭证不能补办", sr.reissue_todo("SRV-FAKE-999")["ok"] is False)

    print("[3] B 新一轮预检 0.82：独立记录，原结论保留")
    rerun = aa.rerun_check(id_b, p_dist="0.82")
    check("重跑登记成功", rerun["ok"] is True, rerun["message"])
    id_b2 = rerun["extra"]["entry_id"]
    child = store.find("aa_check", id_b2)
    check("新轮次为独立待检验记录", child["status"] == "待检验" and child["检验轮次"] == "2")
    check("新轮 P 值 0.82", child["P值分布"] == "0.82")
    check("新轮挂来源ID", child["重跑来源ID"] == id_b)
    check("原轮 B 仍为已通过（两次结论均保留）", store.find("aa_check", id_b)["status"] == "已通过")
    check("重复点击重跑不重复建单", aa.rerun_check(id_b, p_dist="0.82")["extra"]["entry_id"] == id_b2)
    check("AA 记录共 3 条（A、B轮1、B轮2）", len(store.rows("aa_check")) == 3)

    print("[4] 超时后用同一批次号重试原批量作业")
    retry = aa.batch_run_pending([id_a, id_b], batch_no="BATCH-1")
    rextra = retry["extra"]
    check("重试识别为原批次恢复", rextra["replayed"] is True)
    check("原轮通过数仍是 1", rextra["passed_count"] == 1, str(rextra["passed_count"]))
    check("重试不新增核对待办", len(store.rows("sample_ratio")) == 1)
    check("重试不触碰 B 第二轮", store.find("aa_check", id_b2)["status"] == "待检验")
    check("批次回执可列出/恢复", any(j["batch_no"] == "BATCH-1" for j in aa.list_batch_jobs()))
    recovered = aa.get_batch_job("BATCH-1")
    check("恢复的选中记录仍是原两条", recovered["extra"]["entry_ids"] == [id_a, id_b])
    check("恢复结果保留逐条对应", {r["id"] for r in recovered["extra"]["results"]} == {id_a, id_b})

    print("[5] 办理 B 第二轮：0.82 不通过，不放行、不发凭证")
    r2 = aa.run_aa_check(id_b2)
    check("第二轮执行成功有判定", r2["ok"] is True)
    check("第二轮判定偏斜未通过", store.find("aa_check", id_b2)["status"] == "未通过")
    check("第二轮无核对凭证", not store.find("aa_check", id_b2).get("核对凭证"))
    check("第二轮不产生核对待办", len(store.rows("sample_ratio")) == 1)
    blocked = sr.run_check_by_voucher("SRV-EXP-B-AA999")
    check("无对应凭证的核对请求被拒", blocked["ok"] is False)

    print("[6] 凭原凭证办理 B 原先提交的核对")
    done = sr.run_check_by_voucher(voucher_b)
    check("凭证核对办理成功", done["ok"] is True, done["message"])
    ratio_b = next(r for r in store.rows("sample_ratio") if r["核对凭证"] == voucher_b)
    check("实际比例按 10 个有效样本算得 0.5", ratio_b["实际比例"] == "0.5", ratio_b.get("实际比例"))
    check("状态已核对", ratio_b["status"] == "已核对")
    check("固化采用预检为 B 第 1 轮", ratio_b["采用预检"]["检验编码"] == "AA-B"
          and ratio_b["采用预检"]["检验轮次"] == "1")
    check("固化分组快照 10 人", len(ratio_b["采用分组快照"]) == 10)
    check("记录有效样本数", ratio_b["有效样本数"] == 10)
    done_again = sr.run_check_by_voucher(voucher_b)
    check("核对重试幂等不重复办理", done_again["ok"] is True and done_again["extra"]["replayed"] is True)
    check("A 始终不可核对（无凭证无待办）",
          not [r for r in store.rows("sample_ratio") if r["实验编码"] == "EXP-A"])
    # 资格不可串用：B 的凭证解析出的实验只能是 EXP-B
    snap = sr.get_adopted_snapshot(voucher_b)
    check("回查快照说明实际采用预检", snap["ok"] and snap["extra"]["采用预检"]["检验轮次"] == "1")

    print("[7] 复查样本更正一人组别（仍有效，非剔除）")
    target = next(r for r in store.rows("variant_assign")
                  if r["实验编码"] == "EXP-B" and r["用户标识"] == "B-U01")
    moved = va.reassign_user(int(target["id"]), "实验组")
    check("组别更正成功", moved["ok"] is True, moved["message"])
    check("更正后仍是有效用户（重新分配而非剔除）",
          store.find("variant_assign", int(target["id"]))["status"] == "重新分配")
    check("保留变更历史", store.find("variant_assign", int(target["id"])).get("变更历史") == "对照组->实验组")

    print("[8] 复扫分组差异并提出复核")
    rescan = sr.rescan_group_diff(voucher_b)
    check("复扫成功", rescan["ok"] is True, rescan["message"])
    diffs = rescan["extra"]["diffs"]
    check("恰好生成 1 条分组差异", len(diffs) == 1, str(len(diffs)))
    diff = diffs[0]
    check("差异精确指出 B-U01 对照组->实验组",
          diff["用户标识"] == "B-U01" and diff["原分组"] == "对照组" and diff["新分组"] == "实验组")
    diff_id = int(diff["diff_id"])
    slice_row = store.find("segment_slice", diff_id)
    check("差异落在切片模块且维度为分组差异", slice_row["切片维度"] == "分组差异")
    check("差异带复核依据（来源批次/凭证）",
          slice_row["来源核对凭证"] == voucher_b and bool(slice_row["来源核对批次"]))
    rescan2 = sr.rescan_group_diff(voucher_b)
    check("再次复扫幂等，仍是同一条", len(rescan2["extra"]["diffs"]) == 1
          and int(rescan2["extra"]["diffs"][0]["diff_id"]) == diff_id)
    review = sr.raise_review(diff_id, remark="复查样本确认换组")
    check("复核登记成功", review["ok"] is True, review["message"])
    review_row = next(r for r in store.rows("conclusion_review") if r.get("来源差异ID") == diff_id)
    check("评审队列待评审且含复核说明", review_row["status"] == "待评审" and review_row["复核说明"])
    check("重复提出复核不重复登记",
          sr.raise_review(diff_id)["extra"]["review_id"] == review_row["id"])
    check("已办原核对批次仍可查且结论不变",
          sr.get_adopted_snapshot(voucher_b)["extra"]["status"] == "已核对")
    check("原批次快照仍保留更正前分组（回查当时所用分组）",
          next(u for u in ratio_b["采用分组快照"] if u["用户标识"] == "B-U01")["分组名称"] == "对照组")

    print("[9] 旧版按文案计数的回归：偏斜不得被算作通过")
    check("全库通过预检仅 B 轮 1 一条",
          [r["id"] for r in store.rows("aa_check") if r["status"] == "已通过"] == [id_b])
    check("全库未通过为 A 与 B 轮2",
          sorted(r["id"] for r in store.rows("aa_check") if r["status"] == "未通过") == [id_a, id_b2])

    print()
    if FAILS:
        print(f"共 {len(FAILS)} 项失败：")
        for item in FAILS:
            print(" -", item)
        return 1
    print("全部场景断言通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
