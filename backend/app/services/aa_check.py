"""AA预检器领域服务：管理实验上线前的AA一致性检验、P值分布评估与重跑流程。

数据链路位置：上线预检层，消费分组分配器的对照分组数据，在实验启动前执行
AA空转检验，把未通过结论写回实验设计层阻断上线。

本模块承载批量预检的全部一致性规则：
- 操作员多选待检验记录一次提交，服务端逐条处理，返回每条判定与通过总数；
- 批量作业以批次号幂等，重试同一批次只处理未办结记录，通过数只计一次，
  每个通过结果只允许登记一次样本量核对（凭证一一对应）；
- 样本充足但P值分布偏斜与真实通过分别统计，两个实验的资格/凭证不可串用；
- 重跑独立成一条新轮次记录，原轮次结论与凭证保留可回查。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

UNIFORM_BAND = 0.2
MIN_SAMPLE = 10

# 判定类别：真实通过 / 样本量不足 / P值分布偏斜（样本充足但分布不合格）。
VERDICT_PASS = "通过"
VERDICT_SKEWED = "P值分布偏斜"
VERDICT_INSUFFICIENT = "样本量不足"
VERDICT_SKIPPED = "无需处理"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_voucher(exp_code: str, aa_id: int) -> str:
    """凭证按实验与预检记录确定性生成，重试时同一次结果得到同一张凭证。"""
    return f"SRV-{exp_code}-AA{aa_id}"


class AaCheckService(BaseModuleService):
    MODULE = "aa_check"
    ENTITY = "AA检验"
    OPERATION_TERM = "校验"
    LIST_FIELDS = ["检验编码", "实验编码", "检验窗口", "检验结论", "P值分布"]
    REQUIRED_FIELDS = ["检验编码", "实验编码", "检验窗口"]
    STATUS_ORDER = ["待检验", "已通过", "未通过"]
    ACTION_RULES = {"执行AA检验": "已通过", "重跑检验": "未通过"}
    NEGATIVE_ACTIONS = []

    def __init__(self) -> None:
        # 批量作业登记本：batch_no -> 作业回执。内存态独立保存，重跑/超时后可恢复查看。
        self._batch_jobs: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    def _valid_assign_rows(self, exp_code: str) -> list[dict[str, Any]]:
        return [
            r for r in store.rows("variant_assign")
            if r.get("实验编码") == exp_code and r.get("status") != "已剔除"
        ]

    def _classify(self, entry: dict[str, Any], assign_rows: list[dict[str, Any]]) -> tuple[str, bool, str]:
        """返回 (判定类别, 是否通过, 说明)。判定只依据真实数据，不依据回执文案。"""
        if len(assign_rows) < MIN_SAMPLE:
            return VERDICT_INSUFFICIENT, False, f"分组样本 {len(assign_rows)} 不足 {MIN_SAMPLE}"
        try:
            p_value = float(str(entry.get("P值分布", "0.5")))
        except ValueError:
            return VERDICT_SKEWED, False, "P值分布无法解析，按偏斜处理"
        if abs(p_value - 0.5) < UNIFORM_BAND:
            return VERDICT_PASS, True, f"P值分布 {p_value} 均匀"
        return VERDICT_SKEWED, False, f"P值分布 {p_value} 偏斜"

    def _find_ratio_by_voucher(self, voucher: str) -> dict[str, Any] | None:
        return next(
            (r for r in store.rows("sample_ratio") if r.get("核对凭证") == voucher),
            None,
        )

    def _ensure_ratio_todo(self, entry: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """为通过的预检登记样本量核对待办；同一次结果只允许登记一次。

        返回 (核对记录, 是否本次新建)。凭证丢失时由本方法幂等补回。
        """
        exp_code = str(entry.get("实验编码", ""))
        aa_id = int(entry.get("id", 0))
        voucher = make_voucher(exp_code, aa_id)
        existing = self._find_ratio_by_voucher(voucher)
        if existing is not None:
            return existing, False
        ratio_rows = store.rows("sample_ratio")
        todo = {
            "id": max((int(r.get("id", 0)) for r in ratio_rows), default=0) + 1,
            "核对批次": f"SR-AA-{exp_code}-AA{aa_id}",
            "核对凭证": voucher,
            "实验编码": exp_code,
            "来源预检ID": aa_id,
            "来源检验编码": str(entry.get("检验编码", "")),
            "来源轮次": str(entry.get("检验轮次", "1")),
            "计划比例": "0.5000",
            "实际比例": "",
            "偏移量": "",
            "status": "待核对",
            "pending": True,
            "abnormal": False,
        }
        ratio_rows.append(todo)
        return todo, True

    def _evaluate(self, entry_id: int, batch_no: str | None = None) -> dict[str, Any]:
        """对单条预检执行真实判定并落结论；已办结记录重放时返回原结论（幂等）。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {
                "id": entry_id, "ok": False, "passed": False,
                "verdict": VERDICT_SKIPPED, "message": "记录不存在",
                "voucher": None, "ratio_id": None,
            }
        # 已办结：重放不重复计数、不重复登记，回显当时判定，保证重试只计一次。
        if entry.get("status") in ("已通过", "未通过"):
            voucher = entry.get("核对凭证")
            ratio = self._find_ratio_by_voucher(voucher) if voucher else None
            return {
                "id": entry_id,
                "ok": True,
                "passed": entry.get("status") == "已通过",
                "verdict": str(entry.get("判定类别", entry.get("检验结论", ""))),
                "message": f"沿用原判定：{entry.get('检验结论', '')}",
                "voucher": voucher,
                "ratio_id": ratio.get("id") if ratio else None,
                "replayed": True,
            }
        if entry.get("status") != "待检验":
            return {
                "id": entry_id, "ok": False, "passed": False,
                "verdict": VERDICT_SKIPPED, "message": f"状态 {entry.get('status')} 不可检验",
                "voucher": None, "ratio_id": None,
            }

        exp_code = str(entry.get("实验编码", ""))
        assign_rows = self._valid_assign_rows(exp_code)
        verdict, passed, reason = self._classify(entry, assign_rows)
        entry["判定类别"] = verdict
        entry["检验结论"] = reason
        entry["检验时间"] = _now()
        if batch_no:
            entry["批次回执"] = batch_no
        if not entry.get("检验轮次"):
            entry["检验轮次"] = "1"

        voucher: str | None = None
        ratio_id: int | None = None
        if passed:
            entry["status"] = "已通过"
            entry["pending"] = False
            entry["abnormal"] = False
            voucher = make_voucher(exp_code, int(entry["id"]))
            entry["核对凭证"] = voucher
            todo, _created = self._ensure_ratio_todo(entry)
            ratio_id = todo.get("id")
        else:
            # 偏斜与样本不足都是未通过，但类别分别统计，绝不计为通过。
            entry["status"] = "未通过"
            entry["pending"] = True
            entry["abnormal"] = verdict == VERDICT_INSUFFICIENT

        # 把AA结论写回实验设计层阻断/放行上线。
        exp = next((r for r in store.rows("exp_design") if r.get("实验编码") == exp_code), None)
        if exp is not None and exp.get("status") == "待审批":
            exp["AA预检"] = "已通过" if passed else "未通过"
            exp["pending"] = not passed

        return {
            "id": entry_id,
            "ok": True,
            "passed": passed,
            "verdict": verdict,
            "message": f"AA检验{verdict}（{reason}）",
            "voucher": voucher,
            "ratio_id": ratio_id,
        }

    # ------------------------------------------------------------------
    # 单条动作（供通用资源路由 /api/aa_check/{id}/actions 调用）
    # ------------------------------------------------------------------
    def run_aa_check(self, entry_id: int) -> dict[str, Any]:
        """执行AA检验：评估P值分布均匀性并把结论写回实验设计。"""
        result = self._evaluate(entry_id)
        return {"ok": bool(result.get("ok")), "message": result.get("message", ""), "extra": result}

    def rerun_check(self, entry_id: int, p_dist: str | None = None) -> dict[str, Any]:
        """重跑检验：新轮次独立成一条记录，原结论与凭证保留。"""
        parent = store.find(self.MODULE, entry_id)
        if parent is None:
            return {"ok": False, "message": "预检记录不存在"}
        if parent.get("status") not in ("未通过", "已通过"):
            return {"ok": False, "message": "仅已出结论的检验可重跑"}
        rows = store.rows(self.MODULE)
        next_round = int(parent.get("检验轮次", "1") or 1) + 1
        # 幂等：同一父记录同一轮次重复点击不重复建单。
        duplicate = next(
            (r for r in rows
             if r.get("重跑来源ID") == entry_id and str(r.get("检验轮次")) == str(next_round)),
            None,
        )
        if duplicate is not None:
            return {
                "ok": True,
                "message": f"第 {next_round} 轮重跑已存在（检验编码 {duplicate.get('检验编码')}）",
                "extra": {"entry_id": duplicate.get("id"), "round": next_round},
            }
        new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        child = {
            "id": new_id,
            "status": "待检验",
            "pending": True,
            "abnormal": False,
            "检验编码": f"{parent.get('检验编码')}-R{next_round}",
            "实验编码": str(parent.get("实验编码", "")),
            "检验窗口": f"重跑窗口-R{next_round}",
            "检验结论": "",
            "P值分布": p_dist if p_dist is not None else str(parent.get("P值分布", "0.5")),
            "检验轮次": str(next_round),
            "重跑来源ID": entry_id,
            "来源检验编码": str(parent.get("检验编码", "")),
        }
        rows.append(child)
        parent["重跑次数"] = str(int(parent.get("重跑次数", "0") or 0) + 1)
        return {
            "ok": True,
            "message": f"已登记第 {next_round} 轮重跑预检（{child['检验编码']}），原轮次结论保留",
            "extra": {"entry_id": new_id, "round": next_round},
        }

    # ------------------------------------------------------------------
    # 批量检验（核心修复）
    # ------------------------------------------------------------------
    def batch_run_pending(self, entry_ids: list[int] | None = None,
                          batch_no: str | None = None) -> dict[str, Any]:
        """批量执行待检验AA记录：逐条处理、逐条回执、通过数真实统计。

        - 不传 entry_ids 时处理全部待检验记录；
        - batch_no 幂等：同一批次重试只处理仍处于待检验的记录，已办结的回放原判定，
          通过总数按该批次内唯一通过记录计一次；
        - 每个通过结果只登记一次样本量核对待办。
        """
        # 幂等分支：批次已存在则恢复回执，仅补处理尚未办结的选中记录。
        if batch_no and batch_no in self._batch_jobs:
            job = self._batch_jobs[batch_no]
            selected_ids = list(job.get("entry_ids", []))
            results = list(job.get("results", []))
            done_ids = {int(item.get("id")) for item in results}
            for eid in selected_ids:
                if eid not in done_ids:
                    results.append(self._evaluate(eid, batch_no=batch_no))
            job["results"] = results
            job["updated_at"] = _now()
            return self._summarize_job(job, replayed=True)

        rows = store.rows(self.MODULE)
        if entry_ids:
            target = [r for r in rows if int(r.get("id", 0)) in set(entry_ids)]
            missing = sorted(set(entry_ids) - {int(r.get("id", 0)) for r in target})
            if missing:
                return {"ok": False, "message": f"预检记录不存在：{', '.join(map(str, missing))}"}
        else:
            target = [r for r in rows if r.get("status") == "待检验"]
        if not target:
            return {"ok": False, "message": "没有可提交的待检验记录"}

        new_batch_no = batch_no or f"AAB-{_now_ts()}-{len(self._batch_jobs) + 1}"
        results = [self._evaluate(int(r["id"]), batch_no=new_batch_no) for r in target]
        job = {
            "batch_no": new_batch_no,
            "entry_ids": [int(r["id"]) for r in target],
            "results": results,
            "created_at": _now(),
            "updated_at": _now(),
        }
        self._batch_jobs[new_batch_no] = job
        return self._summarize_job(job)

    def _summarize_job(self, job: dict[str, Any], replayed: bool = False) -> dict[str, Any]:
        results: list[dict[str, Any]] = job.get("results", [])
        # 通过/偏斜/不足分别统计；通过按记录唯一计一次。
        passed = sum(1 for r in results if r.get("passed"))
        skewed = sum(1 for r in results if r.get("verdict") == VERDICT_SKEWED)
        insufficient = sum(1 for r in results if r.get("verdict") == VERDICT_INSUFFICIENT)
        vouchers = [
            {"id": r.get("id"), "voucher": r.get("voucher"), "ratio_id": r.get("ratio_id")}
            for r in results if r.get("voucher")
        ]
        summary = {
            "ok": True,
            "message": (
                f"批量AA检验{'恢复' if replayed else '完成'}：通过 {passed}/{len(results)}，"
                f"P值偏斜 {skewed}，样本不足 {insufficient}"
            ),
            "extra": {
                "batch_no": job["batch_no"],
                "entry_ids": job.get("entry_ids", []),
                "total": len(results),
                "passed_count": passed,
                "skewed_count": skewed,
                "insufficient_count": insufficient,
                "vouchers": vouchers,
                "results": results,
                "replayed": replayed,
            },
        }
        return summary

    def list_batch_jobs(self) -> list[dict[str, Any]]:
        """列出批量作业回执，供页面从原批次恢复查看，避免超时后重建一批。"""
        return [
            {
                "batch_no": job["batch_no"],
                "entry_ids": job.get("entry_ids", []),
                "created_at": job.get("created_at", ""),
                "updated_at": job.get("updated_at", ""),
                "passed_count": sum(1 for r in job.get("results", []) if r.get("passed")),
                "total": len(job.get("results", [])),
            }
            for job in self._batch_jobs.values()
        ]

    def get_batch_job(self, batch_no: str) -> dict[str, Any] | None:
        """按批次号恢复当时的选中记录与逐条回执对应关系。"""
        job = self._batch_jobs.get(batch_no)
        if job is None:
            return None
        return self._summarize_job(job, replayed=True)

    # ------------------------------------------------------------------
    # 跨模块消费/生产
    # ------------------------------------------------------------------
    def consume_from_variant_assign(self, exp_code: str) -> dict[str, Any]:
        """读取分组分配器的双组规模，评估AA检验可行性。"""
        rows = self._valid_assign_rows(exp_code)
        ctrl = sum(1 for r in rows if r.get("分组名称") == "对照组")
        treat = sum(1 for r in rows if r.get("分组名称") == "实验组")
        return {
            "ok": ctrl > 0 and treat > 0,
            "对照组规模": ctrl,
            "实验组规模": treat,
            "均衡比": round(min(ctrl, treat) / max(max(ctrl, treat), 1), 4),
        }

    def produce_to_sample_ratio(self, exp_code: str) -> dict[str, Any]:
        """AA通过后触发样本量核对，登记待核对批次（一次结果只登记一次）。"""
        passed_entries = [
            r for r in store.rows(self.MODULE)
            if r.get("实验编码") == exp_code and r.get("status") == "已通过"
        ]
        if not passed_entries:
            return {"ok": False, "message": "AA检验未通过，禁止触发核对"}
        entry = passed_entries[-1]
        todo, created = self._ensure_ratio_todo(entry)
        if not created:
            return {
                "ok": True,
                "message": f"该次AA结果的样本量核对已登记（凭证 {todo.get('核对凭证')}），不重复生成",
                "extra": {"voucher": todo.get("核对凭证"), "ratio_id": todo.get("id"), "created": False},
            }
        return {
            "ok": True,
            "message": "AA已通过，样本量核对批次已登记",
            "extra": {"voucher": todo.get("核对凭证"), "ratio_id": todo.get("id"), "created": True},
        }

    def list_blocked_experiments(self) -> list[str]:
        """列出被AA预检阻断上线的实验编码。"""
        return [
            str(r.get("实验编码", ""))
            for r in store.rows(self.MODULE) if r.get("status") == "未通过"
        ]

    def export_check_summary(self) -> list[dict[str, Any]]:
        """导出AA检验汇总，供报告生成器写入上线合规章节。"""
        return [
            {
                "检验编码": r.get("检验编码", ""),
                "实验编码": r.get("实验编码", ""),
                "检验结论": r.get("检验结论", ""),
                "判定类别": r.get("判定类别", ""),
                "检验轮次": r.get("检验轮次", "1"),
                "P值分布": r.get("P值分布", ""),
                "核对凭证": r.get("核对凭证", ""),
            }
            for r in store.rows(self.MODULE)
        ]

    # ------------------------------------------------------------------
    # 通用动作骨架覆写：状态流转必须走真实判定，禁止直接置为已通过
    # ------------------------------------------------------------------
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        if action == "执行AA检验":
            result = self.run_aa_check(entry_id)
            if not result.get("ok"):
                return None, str(result.get("message")), {}
            return store.find(self.MODULE, entry_id), str(result.get("message")), result.get("extra", {})
        if action == "重跑检验":
            result = self.rerun_check(entry_id)
            if not result.get("ok"):
                return None, str(result.get("message")), {}
            new_id = result.get("extra", {}).get("entry_id")
            entry = store.find(self.MODULE, int(new_id)) if new_id else None
            return entry, str(result.get("message")), result.get("extra", {})
        return super().run_action(entry_id, action)


def _now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)
