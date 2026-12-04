"""词库验收报告领域服务。

售后词包不能直接交给其他班组使用。词包先导入验收报告，由主管对照客户原话
分别试算「退款」「到账」两个范围；试算只读线上词库，不上线、不改原词条和原
优先级。只有某个范围单独验收通过并上架后，线上关键词库才更新；另一个范围可
以继续等待自己的试算或上架结果。

本模块守住几条边界：

* 交换包必须能对照出每条词的类别、出处和原权重。缺权重、缺出处或使用已停用
  类别的行只登记为排除行，不参与试算和发布。
* 验收按范围分别生效，退款不能借用到账的试算或验收结论。
* 验收时冻结该范围“实际词条资格”（线上词条、关键词、权重、状态、类别启用
  状态）作为基线。待发布期间线上词条（例如退款使用的 K9）被替换，基线就对不
  上，该范围退回“须重新试算”，不影响另一个范围。
* 同一词包的重复上传、授权恢复只登记同一来源，不改变上架状态；已撤回的上架
  不能通过重试、重复上传或授权恢复重新生效。
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from hashlib import sha256
import json
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

DEFAULT_SCOPES = ["退款", "到账"]

_ACTION_ALIASES = {
    "导入词包": "import",
    "上传词包": "import",
    "导入交换包": "import",
    "试算": "trial",
    "试算词包": "trial",
    "执行试算": "trial",
    "开始试算": "trial",
    "验收通过": "accept",
    "确认验收": "accept",
    "验收": "accept",
    "上架词包": "publish",
    "确认上架": "publish",
    "发布词包": "publish",
    "上架": "publish",
    "撤回发布": "cancel",
    "撤回上架": "cancel",
    "取消上架": "cancel",
    "授权恢复": "restore",
    "恢复授权": "restore",
    "重复上传": "duplicate",
    "检查范围": "check",
    "检查可用范围": "check",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _today() -> str:
    return date.today().strftime("%Y-%m-%d")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _pick(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row.get(key) is not None and _text(row.get(key)) != "":
            return row.get(key)
    return None


def _weight(value: Any) -> float | None:
    """缺权重或不是数值时返回 None；0 是合法权重。"""
    if value is None or isinstance(value, bool):
        return None
    text = _text(value)
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _norm_scope(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    if "退款" in text or "退费" in text:
        return "退款"
    if "到账" in text or "到帐" in text or "入账" in text:
        return "到账"
    return text if text in DEFAULT_SCOPES else None


def _scope_for_category(category: Any) -> str | None:
    """把类别名映射到验收范围；退款/到账兼容“支付退款”等别名。"""
    text = _text(category)
    if not text:
        return None
    if "退款" in text or "退费" in text:
        return "退款"
    if "到账" in text or "到帐" in text or "入账" in text:
        return "到账"
    return text


def _categories() -> list[dict[str, Any]]:
    return store.rows("category")


def _category_active(category: str) -> bool:
    for row in _categories():
        if _text(row.get("类别名称")) == _text(category):
            return row.get("status") == "已确认" and row.get("启用状态") == "已启用"
    return False


def _category_names() -> dict[str, str]:
    """返回范围 -> 实际类别名（优先已启用的类别）。"""
    names: dict[str, str] = {}
    for row in _categories():
        name = _text(row.get("类别名称"))
        scope = _scope_for_category(name)
        if scope and (scope not in names or (
                row.get("status") == "已确认" and row.get("启用状态") == "已启用")):
            names[scope] = name
    return names


def _word_identity(row: dict[str, Any]) -> str:
    return _text(row.get("词号") or row.get("登记编号") or f"KW-{row.get('id')}")


def _term_match(term: str, text: str) -> bool:
    """客户原话命中词条：整词包含；词条内用顿号/逗号分隔时任一命中。"""
    lowered = text.casefold()
    for part in term.replace("，", ",").replace("、", ",").replace("/", ",").split(","):
        part = part.strip().casefold()
        if part and part in lowered:
            return True
    return False


def _empty_scope() -> dict[str, Any]:
    return {
        "阶段": "已导入",
        "试算": None,
        "验收": None,
        "发布": None,
        "冲突": [],
    }


def _pack_fingerprint(name: str, version: str, source: str, rows: list[Any]) -> str:
    payload = json.dumps(
        {"词包名称": name, "词包版本": version, "来源": source, "明细": rows},
        ensure_ascii=False, sort_keys=True,
    )
    return sha256(payload.encode("utf-8")).hexdigest()


class WordAcceptanceService(BaseModuleService):
    MODULE = "word_acceptance"
    ENTITY = "验收报告"
    OPERATION_TERM = "导入词包"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "词包名称", "词包版本", "来源", "当前阶段",
        "退款范围", "到账范围", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["词包名称", "词包版本", "来源"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"导入词包": "待确认", "撤回发布": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回发布"]

    # ---------------------------------------------------------------- 导入
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """通用工作台登记入口：可带 rows 或“词包明细”JSON。"""
        name = _text(values.get("词包名称"))
        version = _text(values.get("词包版本"))
        source = _text(values.get("来源"))
        missing = [label for label, value in (
            ("词包名称", name), ("词包版本", version), ("来源", source)
        ) if not value]
        if missing:
            return None, missing
        rows = self._rows_from_values(values)
        remark = _text(values.get("备注说明"))
        if remark.startswith("["):
            remark = ""
        entry, message = self.register_pack(
            name=name, version=version, source=source, rows=rows,
            operator=_text(values.get("负责人")) or "系统",
            remark=remark,
        )
        if entry is None:
            return None, [message]
        return entry, []

    @staticmethod
    def _rows_from_values(values: dict[str, Any]) -> list[Any]:
        raw = None
        for key in ("rows", "词包明细", "交换包明细", "词条"):
            if key in values:
                raw = values.get(key)
                break
        if raw is None or raw == "":
            # 共享工作台只有字段输入框，交换包明细可以直接粘贴在备注说明里。
            raw = values.get("备注说明")
        if raw is None or raw == "":
            return []
        if isinstance(raw, list):
            return raw
        if isinstance(raw, str):
            text = raw.strip()
            if not text.startswith("["):
                return []
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return []
            return parsed if isinstance(parsed, list) else []
        return []

    def register_pack(
        self,
        *,
        name: str,
        version: str,
        source: str,
        rows: list[Any],
        operator: str = "系统",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, list[str]]:
        name, version, source = _text(name), _text(version), _text(source)
        if not all((name, version, source)):
            return None, ["词包名称、词包版本、来源均不能为空"]

        table = self._build_table(rows)
        fingerprint = _pack_fingerprint(name, version, source, table)
        with store.edit(self.MODULE):
            reports = store.rows(self.MODULE)
            for existing in reports:
                if _text(existing.get("来源")) != source:
                    continue
                if _text(existing.get("词包指纹")) == fingerprint:
                    self._log(existing, "重复上传", source, operator,
                              "同一来源同一明细，已登记到原报告")
                    if existing.get("status") == "已撤回":
                        return existing, (
                            f"同一词包（来源 {source}）已登记为报告 "
                            f"{existing.get('报告编号')}；报告已撤回，"
                            "重复上传只登记来源，不能重新上架"
                        )
                    return existing, (
                        f"同一词包（来源 {source}）已登记，报告 "
                        f"{existing.get('报告编号')} 未新建；上架状态不变"
                    )
                return None, (
                    f"来源 {source} 已登记为报告 {existing.get('报告编号')}，"
                    "但交换包明细与原登记不一致；同一来源只能登记同一词包"
                )

            report_id = max(
                (int(row.get("id", 0)) for row in reports), default=0
            ) + 1
            ranges = {scope: _empty_scope() for scope in DEFAULT_SCOPES}
            for item in table:
                scope = _scope_for_category(item.get("类别"))
                if item["纳入"] and scope and scope not in ranges:
                    ranges[scope] = _empty_scope()
            report = {
                "id": report_id,
                "报告编号": f"ACC-{report_id:04d}",
                "词包名称": name,
                "词包版本": version,
                "来源": source,
                "导入时间": _now(),
                "当前阶段": "已导入",
                "退款范围": ranges["退款"]["阶段"],
                "到账范围": ranges["到账"]["阶段"],
                "生效版本": version,
                "备注说明": remark or "词库验收报告，线上词库暂不更新",
                "词包指纹": fingerprint,
                "原始词包": rows,
                "对照表": table,
                "范围": ranges,
                "登记日志": [],
                "负责人": operator,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
            }
            reports.append(report)
            self._log(report, "导入词包", source, operator,
                      f"纳入{sum(1 for r in table if r['纳入'])}条，排除"
                      f"{sum(1 for r in table if not r['纳入'])}条")
            self._sync(report)
        included = sum(1 for item in table if item["纳入"])
        return report, (
            f"词库验收报告 {report['报告编号']} 已登记：纳入 {included} 条，"
            f"排除 {len(table) - included} 条；线上词库仍使用旧词库"
        )

    @staticmethod
    def _build_table(rows: list[Any]) -> list[dict[str, Any]]:
        table: list[dict[str, Any]] = []
        for index, raw in enumerate(rows, start=1):
            row = raw if isinstance(raw, dict) else {}
            word_id = _text(_pick(row, "词号", "词条编号", "编号", "word_id"))
            keyword = _text(_pick(row, "关键词", "词", "word", "term"))
            category = _text(_pick(row, "类别", "所属类别", "category"))
            source = _text(_pick(row, "出处", "词条出处", "来源", "source"))
            original_weight = _pick(row, "原权重", "匹配权重", "权重", "weight")
            parsed_weight = _weight(original_weight)

            reason = ""
            if not keyword:
                reason = "缺少关键词"
            elif parsed_weight is None:
                reason = "缺少原权重" if _text(original_weight) == "" else "原权重不是数值"
            elif not category:
                reason = "缺少类别"
            elif not _category_active(category):
                reason = "类别已停用或未启用"
            elif not source:
                reason = "缺少出处"

            table.append({
                "行号": index,
                "词号": word_id or f"W{index:02d}",
                "关键词": keyword,
                "类别": category,
                "出处": source,
                "原权重": "" if original_weight is None else str(original_weight),
                "权重": parsed_weight,
                "纳入": not reason,
                "排除原因": reason,
            })
        return table

    def import_pack(
        self, entry_id: int, rows: list[Any], source: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """再次导入同一报告的交换包；已开始试算后不允许覆盖。

        通用动作「导入词包」不会走这里：登记即导入，已登记后只登记来源。
        """
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            current_source = _text(entry.get("来源"))
            supplied = _text(source) if source is not None else current_source
            if supplied and supplied != current_source:
                return None, "同一词的报告只能登记同样的来源，不能更换来源"
            if entry.get("status") == "已撤回":
                return None, "报告已撤回，导入只登记来源，不能恢复上架"
            if any(
                state.get("阶段") not in ("已导入",)
                for state in (entry.get("范围") or {}).values()
            ):
                return None, "报告已进入试算或验收，不能用新明细覆盖，请另建词包"

            table = self._build_table(rows)
            fingerprint = _pack_fingerprint(
                _text(entry.get("词包名称")), _text(entry.get("词包版本")),
                current_source, table,
            )
            if table and _text(entry.get("词包指纹")) == fingerprint:
                self._log(entry, "重复上传", current_source,
                          _text(entry.get("负责人")), "同一来源同一明细")
                return entry, "同一来源同一明细，已登记到原报告；上架状态不变"

            entry["原始词包"] = rows
            entry["对照表"] = table
            entry["词包指纹"] = fingerprint
            ranges = entry.setdefault("范围", {})
            for scope in DEFAULT_SCOPES:
                ranges.setdefault(scope, _empty_scope())
            for item in table:
                scope = _scope_for_category(item.get("类别"))
                if item["纳入"] and scope and scope not in ranges:
                    ranges[scope] = _empty_scope()
            self._log(entry, "导入词包", current_source,
                      _text(entry.get("负责人")),
                      f"纳入{sum(1 for r in table if r['纳入'])}条")
            self._sync(entry)
        return entry, (
            f"{entry['报告编号']} 已更新交换包：纳入 "
            f"{sum(1 for item in table if item['纳入'])} 条，排除 "
            f"{sum(1 for item in table if not item['纳入'])} 条"
        )

    # ---------------------------------------------------------------- 试算
    def trial_scope(
        self, entry_id: int, scope: str, samples: Any
    ) -> tuple[dict[str, Any] | None, str]:
        scope = _norm_scope(scope) or _text(scope)
        normalized = self._samples(samples)
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            if entry.get("status") == "已撤回":
                return None, "报告已撤回，不能重新试算"
            state = (entry.setdefault("范围", {})).setdefault(scope, _empty_scope())
            if state.get("阶段") == "已上架":
                return None, f"{scope}范围已上架，不能再试算"
            included = self._included(entry, scope)
            if not included:
                return None, (
                    f"{scope}范围没有可用词条：缺原权重、缺出处或使用已停用"
                    "类别的行不参与试算"
                )
            if not normalized:
                return None, f"请提供{scope}范围的客户原话样本后再试算"

            old_rows = self._online_lexicon(scope)
            results = []
            covered = 0
            for sample in normalized:
                hits = [
                    self._word_summary(item) for item in included
                    if _term_match(_text(item.get("关键词")), sample)
                ]
                old_hits = [
                    self._online_summary(row) for row in old_rows
                    if _term_match(_text(row.get("关键词")), sample)
                ]
                if hits:
                    covered += 1
                results.append({
                    "原话": sample,
                    "命中词": hits,
                    "旧词库命中": old_hits,
                    "是否命中": bool(hits),
                })
            passed = covered == len(normalized)
            state["试算"] = {
                "时间": _now(),
                "样本": results,
                "覆盖": f"{covered}/{len(normalized)}",
                "通过": passed,
                "命中词": [self._word_summary(item) for item in included],
                "旧词库": [self._online_summary(row) for row in old_rows],
                "词库版本": self._online_version(scope),
            }
            # 重新试算会作废之前的验收结论，必须重新验收。
            state["验收"] = None
            state["发布"] = None
            state["冲突"] = []
            state["阶段"] = "已试算" if passed else "试算未通过"
            self._log(entry, "试算", _text(entry.get("来源")),
                      _text(entry.get("负责人")),
                      f"{scope}范围覆盖 {covered}/{len(normalized)}")
            self._sync(entry)
            self._refresh(entry)
        if not passed:
            return None, (
                f"{scope}范围试算未通过：客户原话覆盖 {covered}/{len(normalized)}，"
                "请补充词条或核对样本；线上词库未被修改"
            )
        return entry, (
            f"{scope}范围试算通过：{covered}/{len(normalized)} 条客户原话均命中，"
            "线上旧词库和原优先级未被修改"
        )

    @staticmethod
    def _samples(samples: Any) -> list[str]:
        if samples is None:
            return []
        if isinstance(samples, str):
            values = samples.replace("；", "\n").splitlines()
        elif isinstance(samples, (list, tuple)):
            values = [str(item) for item in samples]
        else:
            values = [str(samples)]
        return [value.strip() for value in values if value.strip()]

    def _samples_for(self, entry: dict[str, Any], scope: str) -> Any:
        for key in (f"{scope}试算样本", f"{scope}样本"):
            if entry.get(key):
                return entry.get(key)
        raw = entry.get("试算样本")
        if isinstance(raw, dict):
            return raw.get(scope)
        if raw:
            return raw
        return []

    # ---------------------------------------------------------------- 验收
    def accept_scope(
        self, entry_id: int, scope: str, operator: str = "主管"
    ) -> tuple[dict[str, Any] | None, str]:
        scope = _norm_scope(scope) or _text(scope)
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            if entry.get("status") == "已撤回":
                return None, "报告已撤回，不能验收"
            state = (entry.setdefault("范围", {})).setdefault(scope, _empty_scope())
            if state.get("阶段") == "已上架":
                return None, f"{scope}范围已上架，无需再次验收"
            trial = state.get("试算")
            if not trial or not trial.get("通过"):
                return None, (
                    f"{scope}范围尚未完成试算，不能用其他范围的试算或验收结果代"
                    "替；请先试算本范围客户原话"
                )
            included = self._included(entry, scope)
            if not included:
                return None, f"{scope}范围没有可用词条，不能验收"

            baseline = self._lexicon_snapshot(scope)
            state["验收"] = {
                "时间": _now(),
                "验收人": operator or "主管",
                "范围": scope,
                "词包版本": _text(entry.get("词包版本")),
                "来源": _text(entry.get("来源")),
                "基线": baseline,
                "词条": [self._word_summary(item) for item in included],
                "试算覆盖": trial.get("覆盖"),
            }
            state["阶段"] = "已验收"
            state["冲突"] = []
            self._log(entry, "验收通过", _text(entry.get("来源")), operator,
                      f"{scope}范围验收")
            self._sync(entry)
            self._refresh(entry)
        return entry, (
            f"{scope}范围验收通过，已冻结 {len(baseline.get('词条', []))} 条线上"
            "词条资格；退款与到账各自独立，不会互相借用验收结论"
        )

    # ---------------------------------------------------------------- 上架
    def publish_scope(
        self, entry_id: int, scope: str
    ) -> tuple[dict[str, Any] | None, str]:
        scope = _norm_scope(scope) or _text(scope)
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        if entry.get("status") == "已撤回":
            return None, "报告已撤回，不能重新上架；请另建词包"

        state = (entry.get("范围") or {}).get(scope) or _empty_scope()
        if state.get("阶段") == "已上架":
            return None, f"{scope}范围已上架，不能重复发布"
        if not state.get("验收"):
            note = "退款不能借用同报告里到账的验收批准" if scope == "退款" else (
                f"{scope}范围须单独验收，不能借用其他范围的验收结论")
            return None, f"{scope}范围尚未验收，不能上架；{note}"

        conflicts = self._baseline_conflicts(state, scope)
        if conflicts:
            with store.edit(self.MODULE):
                current = store.find(self.MODULE, entry_id)
                fresh = (current.get("范围") or {}).get(scope) or _empty_scope()
                fresh["阶段"] = "须重新试算"
                fresh["冲突"] = conflicts
                fresh["发布"] = None
                self._log(current, "上架受阻", _text(current.get("来源")),
                          _text(current.get("负责人")),
                          "；".join(conflicts))
                self._sync(current)
            return None, (
                f"{scope}范围的验收基线与线上实际资格冲突："
                f"{'；'.join(conflicts)}。该范围退回须重新试算，"
                "另一个范围的上架不受影响"
            )

        included = self._included(entry, scope)
        if not included:
            return None, f"{scope}范围没有可用词条，缺权重或停用类别的行不能发布"

        # 更新线上词库：撤下本范围旧词条，写入验收通过的词包词条。
        online_entries: list[dict[str, Any]] = []
        with store.edit("keyword_lib"):
            kw_rows = store.rows("keyword_lib")
            for row in kw_rows:
                if (row.get("status") == "已确认"
                        and _scope_for_category(row.get("所属类别")) == scope):
                    row["status"] = "已撤回"
                    row["pending"] = False
                    row["被替换时间"] = _now()
                    row["备注说明"] = (
                        _text(row.get("备注说明"))
                        + f" | 已由验收报告 {entry.get('报告编号')} 上架替换"
                    )
            base_id = max(
                (int(row.get("id", 0)) for row in kw_rows), default=0
            )
            for offset, item in enumerate(included, start=1):
                new_id = base_id + offset
                registration = _text(item.get("词号")) or f"P{offset:02d}"
                if any(
                    _text(row.get("登记编号")) == registration
                    for row in kw_rows
                ):
                    registration = f"{registration}-{entry.get('报告编号')}"
                new_row = {
                    "id": new_id,
                    "关键词": _text(item.get("关键词")),
                    "所属类别": _text(item.get("类别")),
                    "匹配权重": str(item.get("权重", "")),
                    "添加日期": _today(),
                    "登记编号": registration,
                    "负责人": _text(entry.get("负责人")),
                    "生效版本": _text(entry.get("词包版本")),
                    "备注说明": f"验收报告 {entry.get('报告编号')} 上架",
                    "词号": _text(item.get("词号")),
                    "出处": _text(item.get("出处")),
                    "验收报告编号": _text(entry.get("报告编号")),
                    "词库版本": _text(entry.get("词包版本")),
                    "来源": _text(entry.get("来源")),
                    "status": "已确认",
                    "pending": False,
                    "abnormal": False,
                }
                kw_rows.append(new_row)
                online_entries.append(self._online_summary(new_row))

        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            fresh = (current.get("范围") or {}).get(scope) or _empty_scope()
            evidence = {
                "报告编号": _text(current.get("报告编号")),
                "词包名称": _text(current.get("词包名称")),
                "词包版本": _text(current.get("词包版本")),
                "来源": _text(current.get("来源")),
                "范围": scope,
                "发布时间": _now(),
                "生效版本": _text(current.get("词包版本")),
                "基线核对": "通过",
                "词条": online_entries,
                "命中来源": f"验收报告 {current.get('报告编号')}",
            }
            fresh["发布"] = {
                "时间": _now(),
                "生效版本": _text(current.get("词包版本")),
                "词条": online_entries,
                "生效证据": evidence,
            }
            fresh["生效证据"] = evidence
            fresh["阶段"] = "已上架"
            fresh["冲突"] = []
            current["生效版本"] = _text(current.get("词包版本"))
            self._log(current, "上架词包", _text(current.get("来源")),
                      _text(current.get("负责人")), f"{scope}范围上架")
            self._sync(current)
            self._refresh(current)
        return current, (
            f"{scope}范围已上架，线上词库更新为词包版本 "
            f"{entry.get('词包版本')}；生效证据见报告 {entry.get('报告编号')}"
        )

    # ---------------------------------------------------------------- 撤回 / 恢复
    def cancel(
        self, entry_id: int, scope: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        normalized = _norm_scope(scope) if scope else None
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        # 先在独立事务里撤下线上词条，避免嵌套写同一数据库。
        self._retire_published_words(entry)
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            ranges = entry.get("范围") or {}
            targets = [normalized] if normalized else list(ranges)
            changed = []
            for name in targets:
                state = ranges.get(name)
                if not state:
                    continue
                state["阶段"] = "已撤回"
                state["发布"] = None
                state["冲突"] = []
                changed.append(name)
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = False
            self._log(entry, "撤回发布", _text(entry.get("来源")),
                      _text(entry.get("负责人")),
                      f"撤回范围：{'、'.join(changed) or '全部'}")
            self._sync(entry, force_cancelled=True)
            entry["当前阶段"] = "已撤回"
            self._refresh(entry)
        return entry, (
            f"报告 {entry.get('报告编号')} 已撤回（{'、'.join(changed) or '全部'}）；"
            "已取消的上架不能通过重试、重复上传或授权恢复重新生效"
        )

    def restore(
        self, entry_id: int, source: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """授权恢复只登记同一来源，不改变上架状态。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            stored = _text(entry.get("来源"))
            supplied = _text(source) if source is not None else stored
            if supplied and supplied != stored:
                return None, "授权恢复只能登记原词包来源，不能更换来源"
            self._log(entry, "授权恢复", stored, _text(entry.get("负责人")),
                      "仅登记同一来源，不改变上架状态")
            status = entry.get("status")
        if status == "已撤回":
            return entry, (
                "授权恢复已登记同一来源；报告已撤回，不能借此重新上架"
            )
        return entry, "授权恢复已登记同一来源，上架状态保持不变"

    def duplicate_upload(
        self, entry_id: int, rows: list[Any] | None = None, source: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """重复上传同一词包：只登记来源，不重新验证、不恢复上架。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            stored = _text(entry.get("来源"))
            supplied = _text(source) if source is not None else stored
            if supplied and supplied != stored:
                return None, "重复上传只能登记原词包来源，不能更换来源"
            if rows:
                table = self._build_table(rows)
                fingerprint = _pack_fingerprint(
                    _text(entry.get("词包名称")), _text(entry.get("词包版本")),
                    stored, table,
                )
                if fingerprint != _text(entry.get("词包指纹")):
                    return None, "重复上传的交换包明细与原登记不一致，不能登记为同一来源"
            self._log(entry, "重复上传", stored, _text(entry.get("负责人")),
                      "仅登记同一来源，不重新验收、不改变上架状态")
            status = entry.get("status")
        if status == "已撤回":
            return entry, (
                "重复上传已登记同一来源；报告已撤回，不能借重试重新上架"
            )
        return entry, "重复上传已登记同一来源，验证与上架状态保持不变"

    def set_action_input(self, entry_id: int, remark: str) -> None:
        """共享动作接口没有样本字段，备注里的客户原话暂存到待试算范围。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, entry_id)
            if current is not None:
                current["待试算样本"] = remark

    # ---------------------------------------------------------------- 检查
    def check_scopes(self, entry_id: int, persist: bool = False) -> dict[str, Any]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return {"ok": False, "message": f"{self.ENTITY} {entry_id} 不存在"}
        evaluations: dict[str, Any] = {}
        any_conflict = False
        conflicts_to_store: dict[str, list[str]] = {}
        for scope in DEFAULT_SCOPES:
            state = (entry.get("范围") or {}).get(scope) or _empty_scope()
            evaluation = self._evaluate(entry, scope, state)
            evaluations[scope] = evaluation
            if evaluation.get("须重新试算"):
                any_conflict = True
                conflicts_to_store[scope] = evaluation.get("冲突") or []

        if persist and conflicts_to_store:
            with store.edit(self.MODULE):
                current = store.find(self.MODULE, entry_id)
                for scope, conflicts in conflicts_to_store.items():
                    fresh = (current.get("范围") or {}).get(scope) or _empty_scope()
                    if fresh.get("阶段") != "已上架":
                        fresh["阶段"] = "须重新试算"
                        fresh["冲突"] = conflicts
                    self._log(current, "检查范围", _text(current.get("来源")),
                              _text(current.get("负责人")),
                              f"{scope}：" + ("；".join(conflicts) or "正常"))
                self._sync(current)

        return {
            "ok": True,
            "报告编号": entry.get("报告编号"),
            "词包名称": entry.get("词包名称"),
            "词包版本": entry.get("词包版本"),
            "来源": entry.get("来源"),
            "报告状态": entry.get("status"),
            "有冲突": any_conflict,
            **evaluations,
        }

    def _evaluate(
        self, entry: dict[str, Any], scope: str, state: dict[str, Any]
    ) -> dict[str, Any]:
        phase = state.get("阶段")
        published = bool(state.get("发布"))
        conflicts: list[str] = []
        if phase == "已验收" and state.get("验收"):
            conflicts = self._baseline_conflicts(state, scope)
        if phase == "须重新试算":
            conflicts = state.get("冲突") or []

        usable = phase == "已上架"
        publishable = phase == "已验收" and not conflicts
        re_trial = bool(conflicts) or phase == "须重新试算"
        if phase == "已上架":
            note = "已上架，线上模型使用词包版本"
        elif re_trial:
            note = "验收基线与线上实际资格冲突，须重新试算并重新验收"
        elif publishable:
            note = "验收通过且资格一致，可独立上架"
        elif phase == "已试算":
            note = "试算通过，等待本范围验收"
        elif phase == "试算未通过":
            note = "试算未通过，须补充词条或核对样本"
        elif phase == "已撤回":
            note = "已撤回，不能重新上架"
        else:
            note = "尚未试算"

        evidence = state.get("发布", {}).get("生效证据") if published else None
        return {
            "范围": scope,
            "阶段": phase,
            "可用": usable or publishable,
            "已上架": usable,
            "可上架": publishable,
            "须重新试算": re_trial,
            "可继续发布": usable or publishable,
            "冲突": conflicts,
            "说明": note,
            "试算覆盖": (state.get("试算") or {}).get("覆盖"),
            "生效证据": evidence,
        }

    def association_for_scope(
        self, scope: str, report_id: str | None = None
    ) -> dict[str, Any] | None:
        """给意图预测补一条验收关联：已上架优先，其次待上架/须重试算。"""
        normalized = _norm_scope(scope) or _text(scope)
        candidates = []
        for report in store.rows(self.MODULE):
            if report_id and _text(report.get("报告编号")) != _text(report_id):
                continue
            state = (report.get("范围") or {}).get(normalized)
            if state and state.get("阶段") not in ("已撤回", "已导入"):
                candidates.append((report, state))
        if not candidates:
            return None

        def rank(item: tuple[dict[str, Any], dict[str, Any]]) -> int:
            phase = item[1].get("阶段")
            return {"已上架": 0, "已验收": 1, "已试算": 2,
                    "试算未通过": 3, "须重新试算": 4}.get(phase, 5)

        report, state = sorted(candidates, key=rank)[0]
        result = {
            "验收报告编号": report.get("报告编号"),
            "词包名称": report.get("词包名称"),
            "词包版本": report.get("词包版本"),
            "来源": report.get("来源"),
            "范围": normalized,
            "阶段": state.get("阶段"),
            "生效证据": (state.get("发布") or {}).get("生效证据"),
        }
        if state.get("阶段") == "须重新试算":
            result["须重新试算"] = True
            result["冲突"] = state.get("冲突") or []
        else:
            result["须重新试算"] = False
        return result

    def trace_predictions(self, entry_id: int) -> dict[str, Any] | None:
        """发布后回查：本报告涉及的旧预测命中来源保持创建时的原样。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        scopes = [
            scope for scope in DEFAULT_SCOPES
            if any(_scope_for_category(item.get("类别")) == scope
                   for item in (entry.get("对照表") or []))
        ] or list(DEFAULT_SCOPES)
        items = []
        for row in store.rows("intent_predict"):
            scope = _norm_scope(row.get("验收范围"))
            text = _text(row.get("原始咨询"))
            in_scope = scope in scopes or any(
                term in text.casefold()
                for term in ("退款", "退费", "到账", "到帐", "入账")
            )
            if not in_scope:
                continue
            linked = _text(row.get("验收报告编号")) == _text(entry.get("报告编号"))
            items.append({
                "预测登记编号": row.get("登记编号"),
                "原始咨询": row.get("原始咨询"),
                "预测分类": row.get("预测分类"),
                "预测时间": row.get("预测时间"),
                "命中词号": row.get("命中词号"),
                "命中关键词": row.get("命中关键词"),
                "命中来源": row.get("命中来源"),
                "验收报告编号": row.get("验收报告编号"),
                "验收阶段": row.get("验收阶段"),
                "属于本报告": linked,
            })
        return {
            "报告编号": entry.get("报告编号"),
            "范围": scopes,
            "旧预测": [item for item in items if not item["属于本报告"]],
            "本报告预测": [item for item in items if item["属于本报告"]],
            "说明": "预测记录的命中来源在创建时写入，发布后仍保留，不会被新词库覆盖",
        }

    @staticmethod
    def _retire_published_words(entry: dict[str, Any]) -> None:
        """撤回上架时把本报告写入线上词库的词条一并撤下，旧词条不会自动回来。"""
        report_no = _text(entry.get("报告编号"))
        if not report_no:
            return
        with store.edit("keyword_lib"):
            for row in store.rows("keyword_lib"):
                if (row.get("status") == "已确认"
                        and _text(row.get("验收报告编号")) == report_no):
                    row["status"] = "已撤回"
                    row["pending"] = False
                    row["被替换时间"] = _now()
                    row["备注说明"] = (
                        _text(row.get("备注说明"))
                        + f" | 验收报告 {report_no} 已撤回上架"
                    )

    # ---------------------------------------------------------------- 词条快照
    def _included(self, entry: dict[str, Any], scope: str) -> list[dict[str, Any]]:
        return [
            item for item in (entry.get("对照表") or [])
            if item.get("纳入") and _scope_for_category(item.get("类别")) == scope
        ]

    @staticmethod
    def _word_summary(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "词号": item.get("词号"),
            "关键词": item.get("关键词"),
            "类别": item.get("类别"),
            "出处": item.get("出处"),
            "原权重": item.get("原权重"),
        }

    def _online_lexicon(self, scope: str) -> list[dict[str, Any]]:
        active_names = {
            _text(row.get("类别名称")) for row in _categories()
            if row.get("status") == "已确认" and row.get("启用状态") == "已启用"
        }
        return [
            row for row in store.rows("keyword_lib")
            if row.get("status") == "已确认"
            and _scope_for_category(row.get("所属类别")) == scope
            and _text(row.get("所属类别")) in active_names
        ]

    @staticmethod
    def _online_summary(row: dict[str, Any]) -> dict[str, Any]:
        report_id = _text(row.get("验收报告编号"))
        return {
            "词条id": row.get("id"),
            "词号": _word_identity(row),
            "关键词": _text(row.get("关键词")),
            "权重": _text(row.get("匹配权重")),
            "类别": _text(row.get("所属类别")),
            "来源": report_id and f"验收报告 {report_id}" or (
                _text(row.get("出处")) or "线上旧词库"
            ),
            "验收报告编号": report_id,
            "词库版本": _text(row.get("词库版本")) or _text(row.get("生效版本")),
        }

    def _online_version(self, scope: str) -> str:
        versions = sorted({
            _text(row.get("生效版本")) for row in self._online_lexicon(scope)
            if _text(row.get("生效版本"))
        })
        return "、".join(versions) if versions else "线上旧词库"

    def _lexicon_snapshot(self, scope: str) -> dict[str, Any]:
        entries = []
        for row in self._online_lexicon(scope):
            entries.append({
                "词条id": row.get("id"),
                "词号": _word_identity(row),
                "关键词": _text(row.get("关键词")),
                "权重": _text(row.get("匹配权重")),
                "所属类别": _text(row.get("所属类别")),
                "登记编号": _text(row.get("登记编号")),
                "验收报告编号": _text(row.get("验收报告编号")),
            })
        entries.sort(key=lambda item: (
            str(item.get("词号")), str(item.get("词条id"))
        ))
        return {
            "范围": scope,
            "类别启用": {
                name: _category_active(name)
                for name in (_category_names().get(scope),) if name
            },
            "词条": entries,
            "指纹": sha256(
                json.dumps(entries, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        }

    def _baseline_conflicts(
        self, state: dict[str, Any], scope: str
    ) -> list[str]:
        acceptance = state.get("验收") or {}
        baseline = acceptance.get("基线")
        if not baseline:
            return ["缺少验收基线，须重新试算并验收"]
        conflicts: list[str] = []
        current = self._lexicon_snapshot(scope)

        for name, active in (baseline.get("类别启用") or {}).items():
            if not _category_active(name):
                conflicts.append(f"类别「{name}」已停用")
        for name, active in (current.get("类别启用") or {}).items():
            if not active and name not in (baseline.get("类别启用") or {}):
                conflicts.append(f"类别「{name}」已停用")

        old_items = {_text(item.get("词号")): item
                     for item in baseline.get("词条", [])}
        new_items = {_text(item.get("词号")): item
                     for item in current.get("词条", [])}
        for word_id, old in old_items.items():
            new = new_items.get(word_id)
            if new is None:
                conflicts.append(
                    f"词条 {word_id}（{old.get('关键词')}）已不在线上"
                )
                continue
            if (old.get("关键词"), old.get("权重")) != (
                    new.get("关键词"), new.get("权重")):
                conflicts.append(
                    f"词条 {word_id} 已从「{old.get('关键词')} / 权重"
                    f"{old.get('权重')}」变为「{new.get('关键词')} / 权重"
                    f"{new.get('权重')}」"
                )
        for word_id, new in new_items.items():
            if word_id not in old_items:
                conflicts.append(
                    f"线上新增或替换了词条 {word_id}（{new.get('关键词')}）"
                )
        if not conflicts and baseline.get("指纹") != current.get("指纹"):
            conflicts.append("线上词条资格与验收基线不一致")
        return conflicts

    # ---------------------------------------------------------------- 状态
    def _sync(self, entry: dict[str, Any], force_cancelled: bool = False) -> None:
        ranges = entry.get("范围") or {}
        for scope in DEFAULT_SCOPES:
            ranges.setdefault(scope, _empty_scope())
            entry[f"{scope}范围"] = ranges[scope].get("阶段")

        phases = [state.get("阶段") for state in ranges.values()
                  if isinstance(state, dict)]
        if force_cancelled or entry.get("status") == "已撤回":
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = False
        elif all(phase == "已上架" for phase in phases):
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
        else:
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["abnormal"] = any(
                phase in ("须重新试算", "试算未通过") for phase in phases
            )
        entry["当前阶段"] = self._summary_phase(ranges)
        entry["生效版本"] = _text(entry.get("词包版本")) or entry.get("生效版本")

    @staticmethod
    def _refresh(entry: dict[str, Any]) -> None:
        """把范围阶段同步到列表字段；入口报告对象与库内记录一并更新。"""
        ranges = entry.get("范围") or {}
        for scope in DEFAULT_SCOPES:
            entry[f"{scope}范围"] = (ranges.get(scope) or {}).get("阶段")
        if any(not isinstance(value, dict) for value in ranges.values()):
            return
        stored = next(
            (row for row in store.rows(WordAcceptanceService.MODULE)
             if row.get("id") == entry.get("id")), None,
        )
        if stored is not None and stored is not entry:
            for scope in DEFAULT_SCOPES:
                stored[f"{scope}范围"] = entry[f"{scope}范围"]
            for field in ("当前阶段", "生效版本", "status", "pending", "abnormal"):
                stored[field] = entry.get(field)

    @staticmethod
    def _summary_phase(ranges: dict[str, Any]) -> str:
        phases = [state.get("阶段") for state in ranges.values()
                  if isinstance(state, dict)]
        if not phases:
            return "已导入"
        if all(phase == "已撤回" for phase in phases):
            return "已撤回"
        if any(phase == "已上架" for phase in phases):
            if all(phase in ("已上架", "已撤回") for phase in phases):
                return "已上架"
            return "部分上架"
        if any(phase == "须重新试算" for phase in phases):
            return "须重新试算"
        if any(phase == "已验收" for phase in phases):
            return "待上架"
        if any(phase == "已试算" for phase in phases):
            return "已试算"
        if any(phase == "试算未通过" for phase in phases):
            return "试算未通过"
        return "已导入"

    @staticmethod
    def _log(
        entry: dict[str, Any], action: str, source: str, operator: str, note: str
    ) -> None:
        entry.setdefault("登记日志", []).append({
            "动作": action,
            "来源": source,
            "操作人": operator or "系统",
            "时间": _now(),
            "说明": note,
        })

    # ---------------------------------------------------------------- 动作入口
    def run_action(
        self, entry_id: int, action: str
    ) -> tuple[dict[str, Any] | None, str]:
        action = _text(action)
        code = _ACTION_ALIASES.get(action)
        scope = next((name for name in DEFAULT_SCOPES if name in action), None)
        if code is None:
            # 兼容“试算退款咨询”等带业务后缀的动作名。
            for name, target in _ACTION_ALIASES.items():
                if name in action:
                    code = target
                    break
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"

        if code == "import":
            return entry, "交换包已在词库验收报告中登记，线上词库仍使用旧词库"
        if code == "trial":
            scope = scope or _text(entry.get("处理范围")) or self._default_scope(entry)
            if not scope:
                return None, "请指定试算范围（退款或到账）"
            samples = self._samples_for(entry, scope) or entry.get("待试算样本")
            return self.trial_scope(entry_id, scope, samples)
        if code == "accept":
            scope = scope or _text(entry.get("处理范围")) or self._default_scope(entry)
            if not scope:
                return None, "请指定验收范围（退款或到账）"
            return self.accept_scope(entry_id, scope, _text(entry.get("负责人")) or "主管")
        if code == "publish":
            if scope:
                return self.publish_scope(entry_id, scope)
            return self._publish_ready(entry_id)
        if code == "cancel":
            return self.cancel(entry_id, scope)
        if code == "restore":
            return self.restore(entry_id, entry.get("来源"))
        if code == "duplicate":
            rows = self._rows_from_values(entry) or (entry.get("原始词包") or [])
            return self.duplicate_upload(entry_id, rows, entry.get("来源"))
        if code == "check":
            result = self.check_scopes(entry_id, persist=True)
            entry = self.get_entry(entry_id)
            if not result.get("ok"):
                return None, result.get("message", "验收报告不存在")
            return entry, (
                "；".join(
                    f"{name}范围：{result[name]['说明']}"
                    for name in DEFAULT_SCOPES
                    if name in result
                )
            )
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _default_scope(self, entry: dict[str, Any]) -> str | None:
        for scope in DEFAULT_SCOPES:
            state = (entry.get("范围") or {}).get(scope) or {}
            if state.get("阶段") not in (None, "已导入"):
                return scope
        for scope in DEFAULT_SCOPES:
            if self._included(entry, scope):
                return scope
        return None

    def _publish_ready(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        messages = []
        published_any = False
        for scope in DEFAULT_SCOPES:
            state = (entry.get("范围") or {}).get(scope) or {}
            phase = state.get("阶段")
            if phase == "已上架":
                messages.append(f"{scope}范围已上架")
                continue
            if phase != "已验收":
                messages.append(f"{scope}范围未验收，未上架")
                continue
            result, message = self.publish_scope(entry_id, scope)
            published_any = published_any or result is not None
            messages.append(message)
        entry = self.get_entry(entry_id)
        if not published_any and not any(m.endswith("已上架") for m in messages):
            return None, "；".join(messages)
        return entry, "；".join(messages)
