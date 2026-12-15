"""医疗选择题统计。评测脚本和管理端按同一规则从明细计算。"""


def mcq_stats(rows: list[dict]) -> dict:
    """总准确率包含未给选项的题，作答准确率只统计给出选项的题。"""
    correct = answered = answered_correct = 0
    subjects: dict[str, dict[str, int]] = {}
    for row in rows:
        subject = row.get("subject") or "?"
        counts = subjects.setdefault(subject, {"correct": 0, "total": 0})
        ok = bool(row.get("ok"))
        counts["correct"] += ok
        counts["total"] += 1
        correct += ok
        if row.get("picked"):
            answered += 1
            answered_correct += ok

    return {
        "n": len(rows),
        "overall_acc": round(correct / len(rows), 4) if rows else None,
        "answered": answered,
        "no_option": len(rows) - answered,
        "answered_acc": round(answered_correct / answered, 4) if answered else None,
        "by_subject": dict(sorted(subjects.items())),
    }
