<script setup>
import { computed, nextTick, ref } from 'vue'
import { useRouter } from 'vue-router'
import { authenticate } from '../store.js'

const router = useRouter()
const mode = ref('login')
const isRegister = computed(() => mode.value === 'register')
const username = ref('')
const password = ref('')
const displayName = ref('')
const showPassword = ref(false)
const error = ref(null)
const busy = ref(false)
const usernamePattern = '[a-zA-Z0-9_.\\-]+'

function switchMode(nextMode) {
  if (busy.value || nextMode === mode.value) return
  mode.value = nextMode
  password.value = ''
  showPassword.value = false
  error.value = null
}

function onTabKeydown(event) {
  if (busy.value || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  let nextMode = isRegister.value ? 'login' : 'register'
  if (event.key === 'Home') nextMode = 'login'
  if (event.key === 'End') nextMode = 'register'
  switchMode(nextMode)
  nextTick(() => document.getElementById(`auth-${nextMode}-tab`)?.focus())
}

async function submit() {
  if (busy.value) return
  error.value = null
  busy.value = true
  try {
    const payload = { username: username.value.trim(), password: password.value }
    if (isRegister.value) {
      payload.display_name = displayName.value.trim() || payload.username
    }
    await authenticate(payload, isRegister.value)
    await router.push('/console')
  } catch (err) {
    error.value = err
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <aside class="brand-side" aria-label="检索台介绍">
      <div class="brand">
        <svg class="brand-mark" viewBox="0 0 32 36" fill="none" aria-hidden="true">
          <path d="M8 8H5a3 3 0 0 0-3 3v20a3 3 0 0 0 3 3h17a3 3 0 0 0 3-3v-3" />
          <path d="M11 2h12l7 7v16a3 3 0 0 1-3 3H11a3 3 0 0 1-3-3V5a3 3 0 0 1 3-3Z" />
          <path d="M22 2v8h8M14 16h10M14 21h7" />
        </svg>
        <span>检索台</span>
      </div>

      <div class="brand-content">
        <h2>把文档，<br />变成可查证的答案。</h2>
        <p class="brand-description">连接文档与问题，让每个回答都有出处。</p>
        <figure class="document-demo">
          <figcaption>功能示意</figcaption>
          <div class="source-paper">
            <div class="paper-title">
              <svg viewBox="0 0 24 28" fill="none" aria-hidden="true">
                <path d="M4 1h10l7 7v18H4V1Z" />
                <path d="M14 1v8h7M8 14h9M8 19h7" />
              </svg>
              <span>项目文档.md</span>
            </div>
            <p class="source-excerpt">
              <mark>原文是回答的依据，引用让信息可以核验。</mark>
              <span class="source-marker">S1</span>
            </p>
            <div class="document-lines" aria-hidden="true"><span></span><span></span></div>
          </div>
          <div class="answer-paper">
            <span class="answer-label">回答</span>
            <p>基于可见文档作答，并附上原文引用。<span class="answer-source">[S1]</span></p>
          </div>
        </figure>
      </div>
      <p class="brand-footer">文档检索 · 多轮问答 · 原文引用</p>
    </aside>

    <main class="form-side">
      <div class="auth-content">
        <header class="auth-heading">
          <h1>{{ isRegister ? '创建账号' : '欢迎回来' }}</h1>
          <p>{{ isRegister ? '开始整理与探索你的文档。' : '登录后，继续你的文档问答。' }}</p>
        </header>

        <div class="auth-tabs" role="tablist" aria-label="账号访问方式" @keydown="onTabKeydown">
          <button
            id="auth-login-tab"
            type="button"
            role="tab"
            aria-controls="auth-panel"
            :aria-selected="!isRegister"
            :tabindex="isRegister ? -1 : 0"
            :class="{ active: !isRegister }"
            :disabled="busy"
            @click="switchMode('login')"
          >登录</button>
          <button
            id="auth-register-tab"
            type="button"
            role="tab"
            aria-controls="auth-panel"
            :aria-selected="isRegister"
            :tabindex="isRegister ? 0 : -1"
            :class="{ active: isRegister }"
            :disabled="busy"
            @click="switchMode('register')"
          >注册</button>
        </div>

        <div id="auth-panel" role="tabpanel" :aria-labelledby="`auth-${mode}-tab`">
          <form class="auth-form" :aria-busy="busy" @submit.prevent="submit">
            <div class="auth-field">
              <label for="auth-username">用户名</label>
              <input
                id="auth-username"
                v-model="username"
                class="auth-input"
                name="username"
                type="text"
                autocomplete="username"
                autocapitalize="none"
                spellcheck="false"
                required
                :minlength="isRegister ? 3 : 1"
                maxlength="64"
                :pattern="isRegister ? usernamePattern : undefined"
                :title="isRegister ? '3–64 位字母、数字或下划线、点、短横线' : undefined"
                :placeholder="isRegister ? '3–64 位字母、数字或 _ . -' : '输入用户名'"
                :disabled="busy"
                @input="error = null"
              />
            </div>

            <div v-if="isRegister" class="auth-field">
              <label for="auth-display-name">显示名称 <span class="optional-label">选填</span></label>
              <input
                id="auth-display-name"
                v-model="displayName"
                class="auth-input"
                name="display_name"
                type="text"
                autocomplete="nickname"
                maxlength="100"
                placeholder="默认使用用户名"
                :disabled="busy"
                @input="error = null"
              />
            </div>

            <div class="auth-field">
              <label for="auth-password">密码</label>
              <div class="password-input">
                <input
                  id="auth-password"
                  v-model="password"
                  class="auth-input"
                  name="password"
                  :type="showPassword ? 'text' : 'password'"
                  :autocomplete="isRegister ? 'new-password' : 'current-password'"
                  required
                  :minlength="isRegister ? 6 : 1"
                  maxlength="100"
                  :placeholder="isRegister ? '至少 6 位，最多 100 位' : '输入密码'"
                  :disabled="busy"
                  @input="error = null"
                />
                <button
                  class="password-toggle"
                  type="button"
                  :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                  :aria-pressed="showPassword"
                  aria-controls="auth-password"
                  :disabled="busy"
                  @click="showPassword = !showPassword"
                >
                  <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                    <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
                    <circle cx="12" cy="12" r="3" />
                    <path v-if="showPassword" d="m3 3 18 18" />
                  </svg>
                </button>
              </div>
            </div>

            <div v-if="error" class="auth-error" role="alert">
              <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="9" /><path d="M12 7v6M12 16v1" />
              </svg>
              <p>{{ error.message || '暂时无法完成请求，请稍后重试。' }}</p>
            </div>

            <button class="auth-submit" type="submit" :disabled="busy">
              <span v-if="busy" class="submit-spinner" aria-hidden="true"></span>
              <span v-if="busy">{{ isRegister ? '正在创建账号…' : '正在登录…' }}</span>
              <span v-else>{{ isRegister ? '创建账号并登录' : '登录' }}</span>
              <svg v-if="!busy" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M4 12h15m-6-6 6 6-6 6" />
              </svg>
            </button>
          </form>
          <p class="account-note">账号权限及组织成员身份由管理员管理。</p>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped src="../styles/login-view.css"></style>
