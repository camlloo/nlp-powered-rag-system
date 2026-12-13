<script setup>
import { nextTick, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { api } from '../api.js'

const props = defineProps({
  messages: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
  autoDebug: { type: Boolean, default: false },
})
const emit = defineEmits(['ask', 'feedback', 'lit-seal'])

const question = ref('')
const threadEl = ref(null)
const debugOpen = ref(false)
const debug = ref(null)
const debugBusy = ref(false)
const debugError = ref(null)
const copiedIdx = ref(null)

marked.setOptions({ breaks: true, gfm: true })

function submit() {
  const q = question.value.trim()
  if (!q || props.busy) return
  emit('ask', q)
  question.value = ''
}

/* 答案渲染：markdown → 消毒 → [Sn] 注入朱砂引注章 */
function renderAnswer(msg) {
  if (!msg.answer) return ''
  const raw = marked.parse(msg.answer)
  const clean = DOMPurify.sanitize(raw)
  const withSeals = clean.replace(
    /\[S(\d+)\]/g,
    '<span class="seal" data-sid="S$1" role="button" title="查看引注 S$1">$1</span>'
  )
  return withSeals + (msg.streaming ? '<span class="streaming-cursor">▌</span>' : '')
}

/* 朱砂章点击（事件委托，v-html 内的元素不走 Vue 事件） */
function onAnswerClick(event, message) {
  const seal = event.target.closest('.seal')
  if (seal?.dataset.sid) emit('lit-seal', seal.dataset.sid, message)
}

async function copyUser(msg, idx) {
  try {
    await navigator.clipboard.writeText(msg.content)
    copiedIdx.value = idx
    setTimeout(() => (copiedIdx.value = null), 1200)
  } catch {
    /* 剪贴板不可用时静默 */
  }
}

const STATUS_TEXT = {
  insufficient_evidence: '证据不足，已拒绝回答',
  clarification_required: '需要澄清指代对象',
  answer_validation_failed: '引用校验未通过',
}

const STATUS_NOTE = {
  insufficient_evidence:
    '当前没有足够依据回答该问题。可换个问法，或在「文档管理」补充相关文档。',
  clarification_required:
    '问题里用了指代词（如“它”“该产品”），但上一轮的指代对象不明确——请写出具体名称后再问。',
  answer_validation_failed: '',
}


/* ---------- 检索调试 ---------- */
async function loadDebug() {
  const lastQuestion = [...props.messages].reverse().find((m) => m.role === 'user')
  debugBusy.value = true
  debugError.value = null
  try {
    debug.value = await api.debug({
      question: lastQuestion ? lastQuestion.content : 'test',
      top_k: 6,
    })
  } catch (err) {
    debugError.value = err.message
  } finally {
    debugBusy.value = false
  }
}
watch(debugOpen, (open) => {
  if (open && !debug.value) loadDebug()
})

/* 消息增长（流式 delta）与换页时贴底滚动 */
watch(
  () => props.messages.map((m) => (m.answer || '').length).join(','),
  async () => {
    await nextTick()
    threadEl.value?.scrollTo({ top: threadEl.value.scrollHeight, behavior: 'auto' })
  }
)
watch(
  () => props.messages.length,
  async () => {
    if (props.autoDebug) {
      debugOpen.value = true
      await loadDebug()
    } else if (debugOpen.value) {
      await loadDebug()
    }
    await nextTick()
    threadEl.value?.scrollTo({ top: threadEl.value.scrollHeight, behavior: 'smooth' })
  }
)

</script>
<template>
  <div class="panel ask-panel">
    <div class="panel-title">
      <span class="h-serif">对话</span>
    </div>

    <div ref="threadEl" class="thread panel-body">
      <div v-if="!messages.length" class="empty intro">
        <svg viewBox="0 0 120 76" width="120" height="76" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true">
          <rect x="6" y="10" width="78" height="26" rx="4" />
          <path d="M18 20h50M18 28h34" opacity=".5" />
          <rect x="36" y="44" width="78" height="26" rx="4" opacity=".55" />
          <path d="M48 54h50M48 62h34" opacity=".35" />
        </svg>
        <p>提出第一个问题，回答与引用会出现在这里</p>
      </div>

      <div v-for="(msg, i) in messages" :key="i" class="msg" :class="`msg-${msg.role}`">
        <!-- 用户：右侧浅蓝胶囊 + 悬停复制 -->
        <template v-if="msg.role === 'user'">
          <div class="bubble-user">{{ msg.content }}</div>
          <div class="user-actions">
            <button class="act-btn" @click="copyUser(msg, i)">
              {{ copiedIdx === i ? '已复制' : '复制' }}
            </button>
          </div>
        </template>

        <!-- 助手：无卡片平铺正文（markdown 渲染 + 朱砂章） -->
        <template v-else-if="msg.role === 'assistant'">
          <div
            v-if="msg.answer && (msg.status === 'answered' || msg.streaming)"
            class="answer-md"
            @click="onAnswerClick($event, msg)"
            v-html="renderAnswer(msg)"
          ></div>

          <div v-if="msg.status === 'answering' && !msg.answer" class="status-note">
            <strong>检索中…</strong>
          </div>

          <div v-else-if="STATUS_TEXT[msg.status]" class="status-note">
            <strong>{{ STATUS_TEXT[msg.status] }}</strong>
            <span v-if="STATUS_NOTE[msg.status]">{{ STATUS_NOTE[msg.status] }}</span>
          </div>

          <p v-if="msg.error" class="error-note">{{ msg.error }}</p>

          <div v-if="msg.citations?.length" class="cite-strip">
            <span v-for="c in msg.citations" :key="c.citation_id" class="cite-chip">
              {{ c.source_id }} {{ c.document_title }}·v{{ c.document_version }}
            </span>
          </div>

          <div v-if="!msg.streaming && msg.requestId && msg.status === 'answered'" class="assistant-meta">
            <template v-if="!msg.feedbackDone">
              <button class="act-btn" @click="emit('feedback', msg.requestId, 'helpful')">有帮助</button>
              <button class="act-btn" @click="emit('feedback', msg.requestId, 'unhelpful')">没帮助</button>
            </template>
            <span v-else class="fb-done">已记录反馈</span>
          </div>
        </template>

        <div v-else class="error-note">{{ msg.content }}</div>
      </div>

      <div v-if="busy" class="thinking">
        <span class="dot thinking-dot"></span>
        检索中…
      </div>
    </div>

    <!-- 检索调试 -->
    <details class="debug" :open="debugOpen" @toggle="(e) => ((debugOpen = e.target.open), debugOpen && loadDebug())">
      <summary>检索调试</summary>
      <div class="debug-body">
        <p v-if="debugError" class="error-note">{{ debugError }}</p>
        <p v-if="debugBusy" class="empty">加载中…</p>
        <template v-if="debug">
          <div class="dbg-meta">
            terms: {{ debug.terms.join(' / ') || '—' }}
          </div>
          <div class="dbg-cols">
            <div class="dbg-col">
              <div class="dbg-head"><span class="dot" style="background: var(--warn)"></span> 词项通道</div>
              <ol class="dbg-list">
                <li v-for="h in debug.lexical.slice(0, 8)" :key="h.chunk_id">
                  <span class="cid">#{{ h.chunk_id }}</span>
                  <span class="score">{{ h.score.toFixed(4) }}</span>
                </li>
              </ol>
            </div>
            <div class="dbg-col">
              <div class="dbg-head"><span class="dot" style="background: var(--success)"></span> 向量通道</div>
              <ol class="dbg-list">
                <li v-for="h in debug.vector.slice(0, 8)" :key="h.chunk_id">
                  <span class="cid">#{{ h.chunk_id }}</span>
                  <span class="score">{{ h.cosine?.toFixed(4) }}</span>
                </li>
              </ol>
            </div>
            <div class="dbg-col">
              <div class="dbg-head"><span class="dot" style="background: var(--text)"></span> 融合排序</div>
              <ol class="dbg-list">
                <li v-for="h in debug.fused.slice(0, 8)" :key="h.chunk_id">
                  <span class="cid">#{{ h.chunk_id }}</span>
                  <span class="score">{{ h.score.toFixed(4) }}</span>
                </li>
              </ol>
            </div>
          </div>
          <div class="dbg-gate">
            gate: {{ debug.status }} · 余弦 {{ debug.gate?.top_cosine ?? '—' }} · 覆盖 {{ debug.gate?.keyword_coverage ?? '—' }}
          </div>
        </template>
      </div>
    </details>

    <!-- 提问 -->
    <form class="ask-form" @submit.prevent="submit">
      <textarea
        v-model="question"
        rows="2"
        maxlength="2000"
        placeholder="输入你的问题"
        @keydown.enter.exact.prevent="submit"
      ></textarea>
      <button class="btn" type="submit" :disabled="busy || !question.trim()">
        {{ busy ? '检索中…' : '询问' }}
      </button>
    </form>
  </div>
</template>

<style scoped src="../styles/ask-panel.css"></style>
