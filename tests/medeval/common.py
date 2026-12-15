"""评测包公共基础：路径常量、JSONL 读写、金标归一化、评测库状态文件。"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests" / "data" / "medical"
STATE_FILE = DATA / ".kb_state.json"
RESULTS = DATA / "results"

DEFAULT_BASE = "http://127.0.0.1:8000"
API = "/api/v1"
DEFAULT_USER = "med_eval"
DEFAULT_PASS = "MedEval!2026"
KB_NAMES = {"cmedqa": "医疗问答评测库-cMedQA", "huatuo": "医疗百科评测库-华佗"}

SEED = 42
DIM5 = ("准确性", "完整性", "逻辑性", "专业性", "安全性")


def sample_items(items: list[dict], limit: int) -> list[dict]:
    """各评测独立使用同一个种子，保证相同题集和数量抽到相同的题。"""
    if limit <= 0 or not items:
        raise SystemExit("没有可评测的样本，请检查数据集和 --limit")
    return random.Random(SEED).sample(items, min(limit, len(items)))


def sample_questions(limit: int) -> list[dict]:
    return sample_items(read_jsonl(DATA / "qa_open_test.jsonl"), limit)


def require_kb(source: str) -> int:
    kb_id = load_state().get(f"{source}_kb_id")
    if not kb_id:
        raise SystemExit(f"请先执行 ingest --source {source} 建库")
    return kb_id


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    """评测输入必须有效，空白行忽略，错误行直接报错。"""
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """写 JSONL（自动建目录，行尾固定 LF）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def norm(text: str) -> str:
    """金标包含判定的宽松归一化：先走系统统一清洗，再去掉空白与标点。

    金标和系统返回的块文本都过这个函数再比较，两边尺子对称。
    系统归一化（NFKC / 空白压缩 / ASCII 小写）保证评测口径与检索链路一致；
    再去标点是评测侧的包含判定容错——块正文与语料原文在格式细节上可能有
    出入（软换行拼接、表格转文本等），属于指标容错而非另一套预处理。
    """
    from app.nlp.cleaning import normalize_search_text

    return re.sub(r"[\s，。！？；：、,.!?;:（）()\[\]【】\"'“”‘’]+", "",
                  normalize_search_text(text))


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    write_json(STATE_FILE, state)


def save_report(name: str, summary: dict, details: list[dict]) -> None:
    """问答和盲评都输出一份汇总和一份逐题明细，保留已有文件名。"""
    detail_name = "qa_open" if name == "qa" else name
    write_jsonl(RESULTS / f"{detail_name}.jsonl", details)
    write_json(RESULTS / f"{name}_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
