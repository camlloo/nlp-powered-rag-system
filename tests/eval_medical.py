"""医疗评测脚本入口（用法与说明见 medeval.cli 的 --help 文案）。

子命令实现按评测维度拆分在 tests/medeval/ 包内：
cli（参数组装）/ ingest / retrieve / qa / mcq / preference / ragas_eval，
公共部分在 common（路径与数据工具）、client（HTTP 与耗时）、models（网关复用）。
"""

if __name__ == "__main__":
    import sys
    from pathlib import Path

    ROOT = Path(__file__).resolve().parents[1]
    if str(ROOT) not in sys.path:  # 以仓库根为起点解析 tests.medeval 包
        sys.path.insert(0, str(ROOT))

    from tests.medeval.cli import main

    main()
