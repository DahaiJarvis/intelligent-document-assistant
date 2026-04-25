import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/LoginView.vue'),
  },
  {
    path: '/',
    name: 'Layout',
    component: () => import('../views/LayoutView.vue'),
    redirect: '/qa',
    children: [
      {
        path: 'qa',
        name: 'QA',
        component: () => import('../views/QAView.vue'),
      },
      {
        path: 'knowledge',
        name: 'Knowledge',
        component: () => import('../views/KnowledgeView.vue'),
      },
      {
        path: 'knowledge/:id/documents',
        name: 'KbDocs',
        component: () => import('../views/KbDocsView.vue'),
      },
      {
        path: 'users',
        name: 'Users',
        component: () => import('../views/UsersView.vue'),
        meta: { requiresSuperAdmin: true },
      },
      {
        path: 'admin',
        name: 'Admin',
        component: () => import('../views/AdminView.vue'),
        meta: { requiresAdmin: true },
      },
      {
        path: 'monitor',
        name: 'Monitor',
        component: () => import('../views/MonitorView.vue'),
        meta: { requiresAdmin: true },
      },
      {
        path: 'graph',
        name: 'Graph',
        component: () => import('../views/GraphView.vue'),
      },
      {
        path: 'profile',
        name: 'Profile',
        component: () => import('../views/ProfileView.vue'),
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to, from, next) => {
  const token = localStorage.getItem('access_token')
  if (to.name !== 'Login' && !token) {
    next({ name: 'Login' })
  } else if (to.name === 'Login' && token) {
    next({ name: 'QA' })
  } else if (to.meta?.requiresSuperAdmin) {
    const user = JSON.parse(localStorage.getItem('user') || '{}')
    if (user.role !== 'super_admin') {
      next({ name: 'QA' })
    } else {
      next()
    }
  } else if (to.meta?.requiresAdmin) {
    const user = JSON.parse(localStorage.getItem('user') || '{}')
    if (user.role !== 'super_admin' && user.role !== 'admin') {
      next({ name: 'QA' })
    } else {
      next()
    }
  } else {
    next()
  }
})

export default router
