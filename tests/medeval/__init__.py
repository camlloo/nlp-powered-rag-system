"""医疗评测包：eval_medical.py 的子命令实现。

模块划分：common（路径与数据工具）、client（HTTP 与耗时统计）、models（裁判与
向量化，复用 app/ 网关）、ingest / retrieve / qa / mcq / preference /
ragas_eval（六个评测维度各一文件）、cli（argparse 组装，模块 docstring 即 --help 文案）。
"""
