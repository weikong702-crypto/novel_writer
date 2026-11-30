import { createApp } from 'vue'
import { ElLoading } from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import router from './router'
import { createPinia } from 'pinia'

const app = createApp(App)
// 组件由 unplugin-vue-components 按需引入，这里只需注册用到的指令
app.use(ElLoading)
app.use(router)
app.use(createPinia())
app.mount('#app')
