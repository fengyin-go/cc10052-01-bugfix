import { createRouter, createWebHistory } from 'vue-router'

import AaCheckView from '@/views/AaCheckView.vue'
import Overview from '@/views/Overview.vue'
import SampleRatioView from '@/views/SampleRatioView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/aa_check', name: 'aa_check', component: AaCheckView },
    { path: '/sample_ratio', name: 'sample_ratio', component: SampleRatioView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
