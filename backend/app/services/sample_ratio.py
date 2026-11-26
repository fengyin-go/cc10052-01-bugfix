"""样本量核对领域服务：管理实验分组比例的计划与实际核对、偏移告警与阈值判定。

数据链路位置：样本治理层，消费分组分配器的实际分配结果与实验设计的计划比例，
核对偏移量并告警，保证实验分组的统计有效性。

关键一致性规则：
- 核对入口必须带入AA预检签发的样本核对凭证，服务端凭凭证确定能否办理、
  对应哪一次预检结果以及实际采用的分组数据；凭证与实验/预检一一绑定，不可串用；
- 同一次预检结果只生成一条核对批次，核对本身也只执行一次（重试幂等）；
- 核对时固化当时采用的预检与分组快照，已办核对可回查当时分组；
- 复扫发现有效用户在两轮之间换组时，逐人生成分组差异并可据此提出复核。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

OFFSET_THRESHOLD = 0.05


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SampleRatioService(BaseModuleService):
    MODULE = "sample_ratio"
    ENTITY = "核对结果"
    OPERATION_TERM = "校验"
    LIST_FIELDS = ["核对批次", "实验编码", "计划比例", "实际比例", "偏移量"]
    REQUIRED_FIELDS = ["核对批次", "实验编码", "计划比例"]
    STATUS_ORDER = ["待核对", "已核对", "偏移超标"]
    ACTION_RULES = {"执行核对": "已核对", "告警偏移": "偏移超标"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 凭证解析
    # ------------------------------------------------------------------
    def _resolve_by_voucher(self, voucher: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
        """凭凭证定位核对批次与来源AA预检；返回 (核对记录, 预检记录, 错误信息)。"""
        if not voucher or not str(voucher).strip():
            return None, None, "缺少样本核对凭证"
        voucher = str(voucher).strip()
        ratio = next(
            (r for r in store.rows(self.MODULE) if r.get("核对凭证") == voucher),
            None,
        )
        if ratio is None:
            return None, None, f"凭证 {voucher} 无对应核对批次，请先补办原轮次登记"
        aa_id = ratio.get("来源预检ID")
        aa_entry = store.find("aa_check", int(aa_id)) if aa_id else None
        if aa_entry is None:
            return ratio, None, "来源AA预检记录缺失，无法确认办理资格"
        return ratio, aa_entry, ""

    # ------------------------------------------------------------------
    # 比例核对（凭证驱动）
    # ------------------------------------------------------------------
    def run_check_by_voucher(self, voucher: str) -> dict[str, Any]:
        """凭样本核对凭证办理：服务端据此确定资格与实际采用的样本，只执行一次。"""
        ratio, aa_entry, error = self._resolve_by_voucher(voucher)
        if ratio is None:
            return {"ok": False, "message": error}
        if aa_entry is not None and aa_entry.get("status") != "已通过":
            return {
                "ok": False,
                "message": (
                    f"凭证对应预检（{aa_entry.get('检验编码')}）结论为"
                    f"{aa_entry.get('检验结论') or aa_entry.get('status')}，不予放行核对"
                ),
            }
        # 已办理：幂等回显，不重复计算、不重复生成结果。
        if ratio.get("status") in ("已核对", "偏移超标"):
            return {
                "ok": True,
                "message": (
                    f"该凭证的核对已办理（{ratio.get('status')}，实际比例 "
                    f"{ratio.get('实际比例')}），无需重复办理"
                ),
                "extra": {"ratio_id": ratio.get("id"), "replayed": True, "voucher": voucher},
            }

        exp_code = str(ratio.get("实验编码", ""))
        assign_rows = [
            r for r in store.rows("variant_assign")
            if r.get("实验编码") == exp_code and r.get("status") != "已剔除"
        ]
        if not assign_rows:
            ratio["status"] = "偏移超标"
            ratio["abnormal"] = True
            ratio["pending"] = True
            return {"ok": False, "message": "实验无有效分组，核对失败"}

        # 固化本次核对实际采用的预检与分组快照，之后分组变动也能回查当时所用分组。
        snapshot_groups = [
            {
                "用户标识": r.get("用户标识", ""),
                "分组名称": r.get("分组名称", ""),
                "分配批次": r.get("分配批次", ""),
                "分配时间": r.get("分配时间", ""),
            }
            for r in assign_rows
        ]
        ratio["采用分组快照"] = snapshot_groups
        ratio["采用预检"] = {
            "预检ID": aa_entry.get("id") if aa_entry else ratio.get("来源预检ID"),
            "检验编码": aa_entry.get("检验编码", "") if aa_entry else ratio.get("来源检验编码", ""),
            "检验轮次": aa_entry.get("检验轮次", ratio.get("来源轮次", "1")) if aa_entry else ratio.get("来源轮次", "1"),
            "判定类别": aa_entry.get("判定类别", "") if aa_entry else "",
            "核对凭证": voucher,
        }

        exp_count = sum(1 for r in assign_rows if r.get("分组名称") == "实验组")
        actual = round(exp_count / len(assign_rows), 4)
        try:
            planned = float(ratio.get("计划比例", "0.5"))
        except ValueError:
            planned = 0.5
        offset = round(abs(actual - planned), 4)
        ratio["实际比例"] = str(actual)
        ratio["偏移量"] = str(offset)
        ratio["核对时间"] = _now()
        ratio["有效样本数"] = len(assign_rows)
        if offset > OFFSET_THRESHOLD:
            ratio["status"] = "偏移超标"
            ratio["pending"] = True
            ratio["abnormal"] = True
            message = f"偏移 {offset} 超阈值 {OFFSET_THRESHOLD}，已告警"
        else:
            ratio["status"] = "已核对"
            ratio["pending"] = False
            ratio["abnormal"] = False
            message = f"核对通过，实际比例 {actual}，偏移 {offset} 在阈值内"
        return {
            "ok": True,
            "message": message,
            "extra": {
                "ratio_id": ratio.get("id"),
                "voucher": voucher,
                "actual_ratio": actual,
                "offset": offset,
                "sample_size": len(assign_rows),
                "status": ratio["status"],
            },
        }

    def run_check(self, entry_id: int) -> dict[str, Any]:
        """兼容无凭证的旧入口：要求批次自带凭证后转凭证办理。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {"ok": False, "message": "核对批次不存在"}
        voucher = entry.get("核对凭证")
        if not voucher:
            return {"ok": False, "message": "该核对批次无样本核对凭证，请从AA预检批次入口带凭证办理"}
        return self.run_check_by_voucher(str(voucher))

    # ------------------------------------------------------------------
    # 回执丢失补办
    # ------------------------------------------------------------------
    def reissue_todo(self, voucher: str) -> dict[str, Any]:
        """待办登记失去响应时凭凭证补办原轮次：原批次存在则恢复，不新建。"""
        if not voucher or not str(voucher).strip():
            return {"ok": False, "message": "补办必须提供样本核对凭证"}
        voucher = str(voucher).strip()
        existing = next(
            (r for r in store.rows(self.MODULE) if r.get("核对凭证") == voucher),
            None,
        )
        if existing is not None:
            return {
                "ok": True,
                "message": f"原轮次核对批次已恢复（{existing.get('核对批次')}，状态 {existing.get('status')}）",
                "extra": {
                    "ratio_id": existing.get("id"),
                    "voucher": voucher,
                    "created": False,
                    "status": existing.get("status"),
                },
            }
        # 凭证真实存在于AA预检但待办丢失：按原预检补登记同一批次。
        aa_entry = next(
            (r for r in store.rows("aa_check") if r.get("核对凭证") == voucher),
            None,
        )
        if aa_entry is None:
            return {"ok": False, "message": f"凭证 {voucher} 无法识别，不能补办"}
        if aa_entry.get("status") != "已通过":
            return {"ok": False, "message": "来源预检未通过，不能补办核对"}
        rows = store.rows(self.MODULE)
        exp_code = str(aa_entry.get("实验编码", ""))
        todo = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "核对批次": f"SR-AA-{exp_code}-AA{aa_entry.get('id')}",
            "核对凭证": voucher,
            "实验编码": exp_code,
            "来源预检ID": aa_entry.get("id"),
            "来源检验编码": aa_entry.get("检验编码", ""),
            "来源轮次": aa_entry.get("检验轮次", "1"),
            "计划比例": "0.5000",
            "实际比例": "",
            "偏移量": "",
            "status": "待核对",
            "pending": True,
            "abnormal": False,
        }
        rows.append(todo)
        return {
            "ok": True,
            "message": f"已补办原轮次核对批次 {todo['核对批次']}",
            "extra": {"ratio_id": todo["id"], "voucher": voucher, "created": True},
        }

    # ------------------------------------------------------------------
    # 分组差异：有效用户两轮之间换组
    # ------------------------------------------------------------------
    def rescan_group_diff(self, voucher: str) -> dict[str, Any]:
        """用当前有效分组比对核对时采用的分组快照，逐人生成分组差异。"""
        ratio, _aa_entry, error = self._resolve_by_voucher(voucher)
        if ratio is None:
            return {"ok": False, "message": error}
        snapshot = ratio.get("采用分组快照")
        if not snapshot:
            return {"ok": False, "message": "该批次尚未办理核对，无分组快照可比对；请先用凭证完成核对"}
        exp_code = str(ratio.get("实验编码", ""))
        current_rows = [
            r for r in store.rows("variant_assign")
            if r.get("实验编码") == exp_code and r.get("status") != "已剔除"
        ]
        current_by_user = {str(r.get("用户标识", "")): r for r in current_rows}

        diffs: list[dict[str, Any]] = []
        slice_rows = store.rows("segment_slice")
        for old in snapshot:
            uid = str(old.get("用户标识", ""))
            current = current_by_user.get(uid)
            if current is None:
                # 用户已不在有效分组（剔除/失效），不计入“有效用户换组”。
                continue
            old_group = str(old.get("分组名称", ""))
            new_group = str(current.get("分组名称", ""))
            if old_group == new_group:
                continue
            # 同一批次同一用户只保留一条差异（复扫幂等）。
            existing = next(
                (d for d in slice_rows
                 if d.get("来源核对凭证") == voucher and d.get("用户标识") == uid),
                None,
            )
            if existing is not None:
                existing["切片值"] = f"{old_group}->{new_group}"
                existing["分组差异"] = f"{old_group}->{new_group}"
                diffs.append(self._diff_view(existing))
                continue
            diff_id = max((int(r.get("id", 0)) for r in slice_rows), default=0) + 1
            diff_record = {
                "id": diff_id,
                "status": "已计算",
                "pending": True,
                "abnormal": False,
                "切片批次": f"GD-{ratio.get('核对批次')}-{uid}",
                "实验编码": exp_code,
                "切片维度": "分组差异",
                "切片值": f"{old_group}->{new_group}",
                "分组差异": f"{old_group}->{new_group}",
                "用户标识": uid,
                "原分组": old_group,
                "新分组": new_group,
                "来源核对凭证": voucher,
                "来源核对批次": str(ratio.get("核对批次", "")),
                "差异时间": _now(),
                "复核状态": "待复核",
            }
            slice_rows.append(diff_record)
            diffs.append(self._diff_view(diff_record))

        if not diffs:
            return {"ok": True, "message": "复扫完成：有效用户分组与核对快照一致，无换组差异", "extra": {"diffs": []}}
        return {
            "ok": True,
            "message": f"复扫发现 {len(diffs)} 名有效用户换组，已生成分组差异，可据此提出复核",
            "extra": {"voucher": voucher, "diffs": diffs},
        }

    @staticmethod
    def _diff_view(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "diff_id": record.get("id"),
            "用户标识": record.get("用户标识", ""),
            "原分组": record.get("原分组", ""),
            "新分组": record.get("新分组", ""),
            "分组差异": record.get("分组差异", ""),
            "来源核对批次": record.get("来源核对批次", ""),
            "复核状态": record.get("复核状态", ""),
        }

    def raise_review(self, diff_id: int, remark: str | None = None) -> dict[str, Any]:
        """依据分组差异向结论评审队列提出复核；已办原批次保持可查。"""
        diff = store.find("segment_slice", diff_id)
        if diff is None or diff.get("切片维度") != "分组差异":
            return {"ok": False, "message": "分组差异记录不存在"}
        review_rows = store.rows("conclusion_review")
        already = next(
            (r for r in review_rows
             if r.get("来源差异ID") == diff_id and r.get("status") == "待评审"),
            None,
        )
        if already is not None:
            return {
                "ok": True,
                "message": f"该差异的复核已登记（记录编号 {already.get('记录编号')}），不重复提交",
                "extra": {"review_id": already.get("id")},
            }
        review_id = max((int(r.get("id", 0)) for r in review_rows), default=0) + 1
        record_no = f"CONC-GD-{diff_id}"
        review_rows.append({
            "id": review_id,
            "status": "待评审",
            "pending": True,
            "abnormal": False,
            "记录编号": record_no,
            "实验编码": diff.get("实验编码", ""),
            "评审结论": f"分组差异复核：{diff.get('用户标识')} {diff.get('分组差异')}",
            "评审角色": "样本治理复核",
            "评审时间": _now(),
            "来源差异ID": diff_id,
            "复核说明": remark or f"用户 {diff.get('用户标识')} 在两轮之间由{diff.get('原分组')}换至{diff.get('新分组')}",
        })
        diff["复核状态"] = "复核中"
        return {
            "ok": True,
            "message": f"已就差异 {diff.get('用户标识')}（{diff.get('分组差异')}）提出复核（{record_no}）",
            "extra": {"review_id": review_id, "record_no": record_no},
        }

    def get_adopted_snapshot(self, voucher: str) -> dict[str, Any]:
        """样本量核对入口回查该次实际采用的预检与分组数据，据此说明比例口径。"""
        ratio, aa_entry, error = self._resolve_by_voucher(voucher)
        if ratio is None:
            return {"ok": False, "message": error}
        return {
            "ok": True,
            "message": "已返回该次核对实际采用的预检与分组",
            "extra": {
                "核对批次": ratio.get("核对批次"),
                "status": ratio.get("status"),
                "计划比例": ratio.get("计划比例"),
                "实际比例": ratio.get("实际比例"),
                "偏移量": ratio.get("偏移量"),
                "有效样本数": ratio.get("有效样本数"),
                "采用预检": ratio.get("采用预检"),
                "采用分组快照": ratio.get("采用分组快照"),
            },
        }

    # ------------------------------------------------------------------
    # 偏移告警
    # ------------------------------------------------------------------
    def alert_offset(self, entry_id: int) -> dict[str, Any]:
        """把偏移超标批次登记为异常事件，进入质量处置流程。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None or entry.get("status") != "偏移超标":
            return {"ok": False, "message": "仅偏移超标批次可告警"}
        anomaly_rows = store.rows("anomaly_metric")
        anomaly_rows.append({
            "id": max((int(r.get("id", 0)) for r in anomaly_rows), default=0) + 1,
            "异常编号": f"AN-SR-{entry_id}",
            "指标编码": str(entry.get("实验编码", "")),
            "基线区间": str(entry.get("计划比例", "")),
            "观测值": str(entry.get("实际比例", "")),
            "异常评分": "0.7",
            "status": "待确认",
            "pending": True,
            "abnormal": False,
        })
        entry["pending"] = True
        return {"ok": True, "message": f"偏移告警已登记（偏移量 {entry.get('偏移量', '0')}）"}

    def batch_run_pending(self) -> dict[str, Any]:
        """批量执行待核对批次：仅处理带凭证批次，逐条真实判定。"""
        pending = [r for r in store.rows(self.MODULE) if r.get("status") == "待核对"]
        passed, alarmed, blocked = 0, 0, 0
        for row in pending:
            voucher = row.get("核对凭证")
            if not voucher:
                blocked += 1
                continue
            result = self.run_check_by_voucher(str(voucher))
            if result.get("ok") and not result.get("extra", {}).get("replayed"):
                if "超阈值" in str(result.get("message", "")):
                    alarmed += 1
                else:
                    passed += 1
        return {
            "ok": True,
            "message": f"批量核对完成：通过 {passed}，告警 {alarmed}，无凭证受阻 {blocked}",
        }

    def consume_from_variant_assign(self, exp_code: str) -> dict[str, Any]:
        """读取分组分配器的分布统计，作为核对输入。"""
        rows = [r for r in store.rows("variant_assign") if r.get("实验编码") == exp_code]
        if not rows:
            return {"ok": False, "message": "实验无分组数据"}
        valid = [r for r in rows if r.get("status") != "已剔除"]
        return {
            "ok": True,
            "总分配数": len(rows),
            "有效分配数": len(valid),
            "实验组占比": round(sum(1 for r in valid if r.get("分组名称") == "实验组") / max(len(valid), 1), 4),
        }

    def consume_from_exp_design(self, exp_code: str) -> dict[str, Any]:
        """读取实验设计层流量比例作为计划比例。"""
        exp = next((r for r in store.rows("exp_design") if r.get("实验编码") == exp_code), None)
        if exp is None:
            return {"ok": False, "message": "实验方案不存在"}
        ratio = str(exp.get("流量比例", "0.5"))
        try:
            planned = float(ratio) / 100.0 if float(ratio) > 1 else float(ratio)
        except ValueError:
            planned = 0.5
        return {"ok": True, "计划比例": str(planned), "分组策略": exp.get("分组策略", "")}

    def export_offset_trend(self, exp_code: str) -> list[dict[str, Any]]:
        """导出实验偏移趋势，供报告生成器写入样本健康度章节。"""
        return [
            {
                "核对批次": r.get("核对批次", ""),
                "核对凭证": r.get("核对凭证", ""),
                "计划比例": r.get("计划比例", ""),
                "实际比例": r.get("实际比例", ""),
                "偏移量": r.get("偏移量", ""),
            }
            for r in store.rows(self.MODULE) if r.get("实验编码") == exp_code
        ]

    # ------------------------------------------------------------------
    # 通用动作骨架覆写：核对必须带凭证走真实办理
    # ------------------------------------------------------------------
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        if action == "执行核对":
            result = self.run_check(entry_id)
            if not result.get("ok"):
                return None, str(result.get("message")), {}
            return store.find(self.MODULE, entry_id), str(result.get("message")), result.get("extra", {})
        if action == "告警偏移":
            result = self.alert_offset(entry_id)
            if not result.get("ok"):
                return None, str(result.get("message")), {}
            return store.find(self.MODULE, entry_id), str(result.get("message")), result.get("extra", {})
        return super().run_action(entry_id, action)
