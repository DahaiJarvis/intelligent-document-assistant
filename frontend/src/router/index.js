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
        path: 'finance',
        name: 'Finance',
        component: () => import('../views/FinanceView.vue'),
      },
      {
        path: 'legal',
        name: 'Legal',
        component: () => import('../views/LegalView.vue'),
      },
      {
        path: 'compliance',
        name: 'Compliance',
        component: () => import('../views/ComplianceView.vue'),
      },
      {
        path: 'collaboration',
        name: 'Collaboration',
        component: () => import('../views/CollaborationView.vue'),
      },
      {
        path: 'gov-medical',
        name: 'GovMedical',
        component: () => import('../views/GovMedicalView.vue'),
      },
      {
        path: 'platform',
        name: 'Platform',
        component: () => import('../views/PlatformView.vue'),
      },
      {
        path: 'workflow',
        name: 'WorkflowList',
        component: () => import('../views/WorkflowListView.vue'),
      },
      {
        path: 'profile',
        name: 'Profile',
        component: () => import('../views/ProfileView.vue'),
      },
    ],
  },
  {
    path: '/workflow/editor/:id?',
    name: 'WorkflowEditor',
    component: () => import('../views/WorkflowEditorView.vue'),
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to, from, next) => {
  const { useAuthStore } = await import('../stores/auth')
  const authStore = useAuthStore()

  const isAuthenticated = await authStore.checkAuth()

  if (to.name !== 'Login' && !isAuthenticated) {
    next({ name: 'Login' })
  } else if (to.name === 'Login' && isAuthenticated) {
    next({ name: 'QA' })
  } else if (to.meta?.requiresSuperAdmin) {
    if (!authStore.isSuperAdmin) {
      next({ name: 'QA' })
    } else {
      next()
    }
  } else if (to.meta?.requiresAdmin) {
    if (!authStore.isAdmin) {
      next({ name: 'QA' })
    } else {
      next()
    }
  } else {
    next()
  }
})

export default router
