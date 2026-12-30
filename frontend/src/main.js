import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import router from './router'
import './styles/tokens.css'
import './styles/main.css'

const app = createApp(App)

app.use(createPinia())
app.use(router)
// 全量引入 Element Plus：课设阶段图省事，打包体积不是瓶颈
app.use(ElementPlus, { locale: zhCn })

app.mount('#app')
