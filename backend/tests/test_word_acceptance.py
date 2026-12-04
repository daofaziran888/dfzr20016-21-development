"""词库验收报告：范围独立试算/验收/上架，K9 基线冲突，来源与回查。"""
import json

import pytest

def _store():
    from app import store as store_module
    return store_module.store


def _svc():
    from app.services.word_acceptance import WordAcceptanceService
    return WordAcceptanceService()


def _inquiry():
    from app.services.inquiry import InquiryService
    return InquiryService()


def _category(name: str, category_id: int):
    with _store().edit("category"):
        _store().rows("category").append({
            "id": category_id, "类别名称": name, "关键词集": name, "优先级": "1",
            "启用状态": "已启用", "登记编号": f"CATE-{category_id}",
            "负责人": "t", "生效版本": "v1", "备注说明": "",
            "status": "已确认", "pending": False, "abnormal": False,
        })


def _online_word(word_id: str, keyword: str, category: str, row_id: int):
    with _store().edit("keyword_lib"):
        _store().rows("keyword_lib").append({
            "id": row_id, "关键词": keyword, "所属类别": category,
            "匹配权重": "1.0", "登记编号": word_id, "词号": word_id,
            "添加日期": "2026-11-01", "负责人": "t", "生效版本": "旧库",
            "备注说明": "", "status": "已确认", "pending": False, "abnormal": False,
        })


def _threshold(name: str, value: str, row_id: int):
    with _store().edit("threshold"):
        _store().rows("threshold").append({
            "id": row_id, "参数名称": name, "当前阈值": value, "生效时间": "2026-11-01",
            "调整原因": "test", "登记编号": f"THRE-{row_id}", "负责人": "t",
            "生效版本": "v1", "备注说明": "", "status": "已确认",
            "pending": False, "abnormal": False,
        })


@pytest.fixture
def k9(isolated_store):
    _category("退款", 101)
    _category("到账", 102)
    _online_word("K9", "退款进度", "退款", 901)
    _online_word("A1", "何时到账", "到账", 902)
    _threshold("min_confidence", "0.05", 71)
    _threshold("confidence_margin", "0.01", 72)
    return _svc()


ROW_SET = [
    {"词号": "R1", "关键词": "退款进度", "类别": "退款", "出处": "售后退款词包", "原权重": "1.2"},
    {"词号": "R2", "关键词": "退款没到", "类别": "退款", "出处": "售后退款词包", "原权重": "0.8"},
    {"词号": "A2", "关键词": "到账时间", "类别": "到账", "出处": "售后到账词包", "原权重": "1.0"},
    {"词号": "X1", "关键词": "缺权重词", "类别": "退款", "出处": "词包", "原权重": ""},
    {"词号": "X2", "关键词": "停用类别词", "类别": "历史废弃", "出处": "词包", "原权重": "1.0"},
    {"词号": "X3", "关键词": "缺出处词", "类别": "到账", "原权重": "1.0"},
]


def _import(service, rows=None, source="售后-退款与到账-20261204"):
    return service.register_pack(
        name="K9交换包", version="v2.0", source=source,
        rows=rows or ROW_SET, operator="售后小李",
    )


def test_import_keeps_old_lexicon_and_reports_excluded_rows(k9):
    report, message = _import(k9)
    assert report is not None, message
    assert report["退款范围"] == "已导入"
    assert report["到账范围"] == "已导入"
    assert len(report["对照表"]) == 6
    excluded = [row for row in report["对照表"] if not row["纳入"]]
    assert {row["词号"] for row in excluded} == {"X1", "X2", "X3"}
    reasons = {row["词号"]: row["排除原因"] for row in excluded}
    assert reasons["X1"] == "缺少原权重"
    assert reasons["X2"] == "类别已停用或未启用"
    assert reasons["X3"] == "缺少出处"
    # 线上仍用旧词库，原词条没有被试算改动
    online = [(r.get("词号"), r.get("status")) for r in _store().rows("keyword_lib")]
    assert ("K9", "已确认") in online


def test_trial_is_read_only(k9):
    report, _ = _import(k9)
    _, message = k9.trial_scope(report["id"], "退款", ["退款进度怎么查", "退款没到"])
    assert "试算通过" in message
    assert k9.get_entry(report["id"])["退款范围"] == "已试算"
    online = [r for r in _store().rows("keyword_lib") if r.get("词号") in ("K9", "A1")]
    assert all(r["status"] == "已确认" for r in online)
    assert all(r["匹配权重"] == "1.0" for r in online)


def test_scope_acceptance_cannot_be_borrowed(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度怎么查"])
    entry, message = k9.accept_scope(report["id"], "到账", "主管")
    assert entry is None
    assert "尚未完成试算" in message
    entry, message = k9.publish_scope(report["id"], "退款")
    assert entry is None
    assert "不能借用" in message


def test_refund_baseline_conflict_only_blocks_refund(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度怎么查"])
    k9.accept_scope(report["id"], "退款", "主管")

    # 待发布期间：退款使用的 K9 被替换；到账样本未变化。
    with _store().edit("keyword_lib"):
        rows = _store().rows("keyword_lib")
        for row in rows:
            if row.get("词号") == "K9":
                row["status"] = "已撤回"
        rows.append({
            "id": 999, "关键词": "退款到账时限", "所属类别": "退款",
            "匹配权重": "1.5", "登记编号": "K9B", "词号": "K9B",
            "添加日期": "2026-12-04", "负责人": "运营", "生效版本": "v2.0",
            "备注说明": "K9 替换", "status": "已确认", "pending": False, "abnormal": False,
        })

    k9.trial_scope(report["id"], "到账", ["到账时间怎么查"])
    k9.accept_scope(report["id"], "到账", "主管")
    entry, message = k9.publish_scope(report["id"], "到账")
    assert entry is not None, message
    assert entry["到账范围"] == "已上架"

    entry, message = k9.publish_scope(report["id"], "退款")
    assert entry is None
    assert "K9" in message
    assert "须重新试算" in message
    state = k9.get_entry(report["id"])
    assert state["退款范围"] == "须重新试算"
    assert state["到账范围"] == "已上架"


def test_publish_writes_evidence_and_keeps_old_prediction_origin(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度查一下"])
    k9.accept_scope(report["id"], "退款", "主管")

    _inquiry().create_entry({
        "用户编号": "U1", "咨询内容": "退款进度查一下",
        "咨询渠道": "在线客服", "负责人": "客服A",
    })
    old = [r for r in _store().rows("intent_predict")
           if r.get("原始咨询") == "退款进度查一下"][-1]
    assert old["命中来源"] == "线上旧词库"
    assert old["验收报告编号"] == report["报告编号"]

    entry, message = k9.publish_scope(report["id"], "退款")
    assert entry is not None, message
    entry = k9.get_entry(report["id"])
    evidence = entry["范围"]["退款"]["生效证据"]
    assert evidence["报告编号"] == report["报告编号"]
    assert evidence["词包版本"] == "v2.0"
    assert {item["词号"] for item in evidence["词条"]} == {"R1", "R2"}

    # 发布后旧预测的命中来源仍可回查
    trace = k9.trace_predictions(report["id"])
    assert old["登记编号"] in {item["预测登记编号"] for item in trace["本报告预测"]}
    assert all(item["命中来源"] == "线上旧词库" for item in trace["本报告预测"])

    # 新预测关联到验收报告和实际词号
    _inquiry().create_entry({
        "用户编号": "U2", "咨询内容": "退款进度怎么查",
        "咨询渠道": "在线客服", "负责人": "客服B",
    })
    new = [r for r in _store().rows("intent_predict")
           if r.get("原始咨询") == "退款进度怎么查"][-1]
    assert new["验收报告编号"] == report["报告编号"]
    assert new["命中词号"] == "R1"
    assert new["命中来源"] == f"验收报告 {report['报告编号']}"


def test_duplicate_and_restore_only_log_source(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度怎么查"])
    k9.accept_scope(report["id"], "退款", "主管")
    k9.publish_scope(report["id"], "退款")

    _, message = k9.duplicate_upload(report["id"], ROW_SET, report["来源"])
    assert "不改变" in message or "保持不变" in message
    _, message = k9.restore(report["id"], report["来源"])
    assert "上架状态保持" in message
    logs = [log["动作"] for log in k9.get_entry(report["id"])["登记日志"]]
    assert "重复上传" in logs and "授权恢复" in logs


def test_cancelled_publish_cannot_be_restored(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度怎么查"])
    k9.accept_scope(report["id"], "退款", "主管")
    k9.publish_scope(report["id"], "退款")
    _, message = k9.cancel(report["id"], "退款")
    assert "不能" in message
    entry = k9.get_entry(report["id"])
    assert entry["退款范围"] == "已撤回"
    assert entry["status"] == "已撤回"
    _, message = k9.restore(report["id"], report["来源"])
    assert "不能借此重新上架" in message
    _, message = k9.duplicate_upload(report["id"], ROW_SET, report["来源"])
    assert "不能借重试重新上架" in message
    assert k9.get_entry(report["id"])["退款范围"] == "已撤回"


def test_same_source_cannot_register_different_pack(k9):
    report, _ = _import(k9)
    changed = [dict(row) for row in ROW_SET]
    changed[0]["原权重"] = "1.3"
    entry, message = k9.register_pack(
        name="K9交换包", version="v2.0", source=report["来源"], rows=changed,
    )
    assert entry is None
    assert "同一来源" in message


def test_check_scopes_reports_usable_ranges(k9):
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "到账", ["到账时间怎么查"])
    k9.accept_scope(report["id"], "到账", "主管")
    result = k9.check_scopes(report["id"])
    assert result["到账"]["可上架"] is True
    assert result["退款"]["可用"] is False
    assert result["退款"]["阶段"] == "已导入"


def test_predictions_link_to_acceptance_report(k9, isolated_store):
    from app.services.intent_predict import IntentPredictService
    report, _ = _import(k9)
    k9.trial_scope(report["id"], "退款", ["退款进度怎么查"])
    k9.accept_scope(report["id"], "退款", "主管")
    result = IntentPredictService().predict_intent("退款进度怎么查")
    assert result["验收报告"]["验收报告编号"] == report["报告编号"]
    assert result["命中来源"]["词号"] == "K9"
