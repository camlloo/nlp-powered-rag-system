"""问答结果的状态常量：编排和流式收尾共用这几个字符串。"""

INSUFFICIENT_ANSWER = "当前知识库中未找到足够依据回答该问题。"
STALE_MESSAGE = "知识库状态已变化，请重新提问"
STALE_CODE = "index_state_changed"
