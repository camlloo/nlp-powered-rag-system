<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  checkReady,
  handleError,
  isAdmin,
  loadMoreConversations,
  logout,
  newTask,
  refreshConversations,
  refreshDocs,
  removeConversation,
  store,
} from '../store.js'

const route = useRoute()
const router = useRouter()
const pageTitle = computed(() => route.meta.title || '')

const NAV = [
  { to: '/docs', label: '文档管理' },
  { to: '/eval', label: '模型评测', admin: true },
  { to: '/org-tags', label: '组织标签', admin: true },
  { to: '/users', label: '用户管理', admin: true },
  { to: '/settings', label: '系统设置' },
  { to: '/console', label: '任务' },
]

/* 提示条自动消失：普通提示 6s，失败类 12s；也可点击手动关闭 */
let noticeTimer = 0
watch(() => store.notice, (text) => {
  clearTimeout(noticeTimer)
  if (!text) return
  const ms = text.includes('失败') ? 12000 : 6000
  noticeTimer = setTimeout(() => { store.notice = '' }, ms)
})
onUnmounted(() => clearTimeout(noticeTimer))

const activeConversationId = computed(() => Number(route.query.id) || null)
const showSearch = ref(false)
const keyword = ref('')
const filteredConversations = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return store.conversations
  return store.conversations.filter((c) => c.title.toLowerCase().includes(kw))
})

function openConversation(id) {
  router.push({ path: '/console', query: { id } })
}
function createTask() {
  newTask()
  router.push({ path: '/console' })
}
function onKeydown(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'n') {
    event.preventDefault()
    createTask()
  }
}

/* 删除任务：两击确认（与知识库删除交互一致） */
const confirmDeleteId = ref(null)
let confirmTimer = null
function requestDelete(conv) {
  if (confirmDeleteId.value === conv.conversation_id) {
    clearTimeout(confirmTimer)
    confirmDeleteId.value = null
    removeConversation(conv.conversation_id).catch(handleError)
    if (activeConversationId.value === conv.conversation_id) createTask()
    return
  }
  confirmDeleteId.value = conv.conversation_id
  clearTimeout(confirmTimer)
  confirmTimer = setTimeout(() => (confirmDeleteId.value = null), 3000)
}

function relTime(value) {
  if (!value) return ''
  const diff = (Date.now() - new Date(value).getTime()) / 1000
  if (diff < 60) return '刚刚'
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟`
  if (diff < 86400) return `${Math.floor(diff / 3600)}小时`
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}天`
  if (diff < 86400 * 30) return `${Math.floor(diff / (86400 * 7))}周`
  return `${Math.floor(diff / (86400 * 30))}月`
}

onMounted(() => {
  checkReady()
  refreshDocs().catch(handleError)
  refreshConversations().catch(handleError)
  window.addEventListener('keydown', onKeydown)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  clearTimeout(confirmTimer)
})

</script>

<template>
  <div class="shell">
    <!-- 左侧边栏 -->
    <aside class="sidebar">
      <RouterLink to="/console" class="side-brand h-serif">检索台</RouterLink>
      <p class="side-sub eyebrow">管理后台</p>

      <button class="btn new-task" @click="createTask">
        <span class="new-plus">＋</span> 新建任务
        <span class="kbd-hint">Ctrl+N</span>
      </button>

      <nav class="side-nav">
        <RouterLink
          v-for="item in NAV.filter((n) => !n.admin || isAdmin)"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: route.path === item.to }"
        >
          <span class="nav-marker"></span>
          {{ item.label }}
        </RouterLink>
      </nav>

      <!-- 任务列表 -->
      <div class="task-head">
        <span class="eyebrow">任务列表</span>
        <button
          class="search-toggle"
          :class="{ on: showSearch }"
          :title="showSearch ? '关闭搜索' : '搜索任务'"
          @click="((showSearch = !showSearch), (keyword = ''))"
        >
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.8-3.8" />
          </svg>
        </button>
      </div>
      <input
        v-if="showSearch"
        v-model="keyword"
        type="text"
        class="task-search"
        placeholder="搜索任务"
        aria-label="搜索任务"
      />
      <div class="task-scroll">
        <ul class="task-list">
          <li
            v-for="conv in filteredConversations"
            :key="conv.conversation_id"
            class="task-item"
            :class="{ active: conv.conversation_id === activeConversationId }"
            @click="openConversation(conv.conversation_id)"
          >
            <span class="task-title">{{ conv.title }}</span>
            <span class="task-time">{{ relTime(conv.updated_at) }}</span>
            <button
              class="task-del"
              :class="{ armed: confirmDeleteId === conv.conversation_id }"
              :title="confirmDeleteId === conv.conversation_id ? '再次点击确认删除' : '删除任务'"
              @click.stop="requestDelete(conv)"
            >
              {{ confirmDeleteId === conv.conversation_id ? '确认?' : '×' }}
            </button>
          </li>
        </ul>
        <p v-if="!filteredConversations.length" class="empty task-empty">
          {{ store.conversations.length ? '没有匹配的任务' : '还没有任务——提问后自动出现在这里' }}
        </p>
        <button
          v-if="store.conversationsLoaded < store.conversationsTotal"
          class="more-btn"
          @click="loadMoreConversations().catch(handleError)"
        >
          显示更多
        </button>
      </div>

      <div class="side-user" v-if="store.currentUser">
        <span class="user-tag">{{ store.currentUser.display_name }}</span>
        <span class="side-username">@{{ store.currentUser.username }}</span>
        <span v-if="isAdmin" class="badge badge-warn">管理员</span>
      </div>
      <button class="logout-btn" @click="logout">退出登录</button>
    </aside>

    <!-- 右侧：顶栏 + 内容区 -->
    <div class="shell-main">
      <header class="topbar">
        <span class="h-serif page-title">{{ pageTitle }}</span>
        <div class="health">
          <span class="dot" :class="store.readyz ? 'dot-ok' : 'dot-bad'"></span>
          <span>{{ store.readyz ? '服务就绪' : '服务不可达' }}</span>
        </div>
      </header>

      <main class="admin-main">
        <div
          v-if="store.notice"
          class="notice"
          role="status"
          title="点击关闭"
          @click="store.notice = ''"
        >{{ store.notice }}</div>
        <RouterView />
      </main>
    </div>
  </div>
</template>

<style scoped src="../styles/admin-layout.css"></style>
