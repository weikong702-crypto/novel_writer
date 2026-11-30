<template>
  <div id="app">
    <!-- 顶部导航条 -->
    <header class="topbar">
      <div class="topbar-inner">
        <div class="brand" @click="goHome">
          <el-icon class="brand-icon"><Reading /></el-icon>
          <span class="brand-name">小说工坊</span>
        </div>
        <nav class="topnav">
          <router-link to="/novels" class="nav-link" active-class="active">小说库</router-link>
          <router-link to="/inspiration" class="nav-link" active-class="active">灵感</router-link>
          <router-link to="/skills" class="nav-link" active-class="active">Skill 管理</router-link>
        </nav>
        <div class="spacer"></div>
        <el-tooltip content="设置" placement="bottom">
          <el-button class="settings-btn" circle text :icon="Setting" @click="goSettings" />
        </el-tooltip>
      </div>
    </header>

    <main class="main">
      <router-view />
    </main>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { Reading, Setting } from '@element-plus/icons-vue'

const router = useRouter()

function goHome() {
  router.push('/novels')
}

function goSettings() {
  router.push('/settings')
}
</script>

<style>
:root {
  --app-bg: #f4f6f9;
  --app-primary: #409eff;
  --app-content-max: 1360px;
  --app-card-radius: 10px;
}

html,
body,
#app {
  margin: 0;
  padding: 0;
  height: 100%;
  font-family: 'Helvetica Neue', Helvetica, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  background-color: var(--app-bg);
  color: #303133;
}

/* 页面内容统一最大宽度并居中，避免超宽屏下被拉散 */
.main > * {
  width: 100%;
  max-width: var(--app-content-max);
  margin: 0 auto;
  box-sizing: border-box;
}

/* 卡片圆角统一，页面更柔和 */
.el-card {
  border-radius: var(--app-card-radius) !important;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 100;
  height: 56px;
  background-color: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid #e4e7ed;
  box-shadow: 0 1px 6px rgba(0, 0, 0, 0.05);
}

.topbar-inner {
  display: flex;
  align-items: center;
  gap: 28px;
  height: 100%;
  max-width: var(--app-content-max);
  margin: 0 auto;
  padding: 0 24px;
  box-sizing: border-box;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  user-select: none;
}

.brand-icon {
  font-size: 22px;
  color: #409eff;
}

.brand-name {
  font-size: 17px;
  font-weight: 700;
  color: #303133;
  letter-spacing: 1px;
}

.topnav {
  display: flex;
  align-items: center;
  gap: 6px;
}

.nav-link {
  padding: 6px 14px;
  border-radius: 6px;
  font-size: 14px;
  color: #606266;
  text-decoration: none;
  transition: all 0.15s;
}

.nav-link:hover {
  color: #409eff;
  background-color: #ecf5ff;
}

.nav-link.active {
  color: #409eff;
  background-color: #ecf5ff;
  font-weight: 600;
}

.spacer {
  flex: 1;
}

.settings-btn {
  font-size: 18px;
  color: #606266;
}

@media (max-width: 640px) {
  .topbar-inner {
    gap: 12px;
    padding: 0 12px;
  }

  .brand-name {
    display: none;
  }

  .nav-link {
    padding: 6px 10px;
  }
}
</style>
