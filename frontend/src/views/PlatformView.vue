<template>
  <div class="platform-container">
    <div class="page-header">
      <h2>开放平台</h2>
      <p class="page-desc">API管理、插件市场、多租户SaaS管理</p>
    </div>

    <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
      <el-radio-button label="apiKeys">API密钥</el-radio-button>
      <el-radio-button label="pluginMarket">插件市场</el-radio-button>
      <el-radio-button label="tenantManage">租户管理</el-radio-button>
      <el-radio-button label="sdkModules">行业模块</el-radio-button>
    </el-radio-group>

    <!-- API密钥管理 -->
    <div v-if="activeTab === 'apiKeys'" class="tab-content">
      <div class="section-header">
        <h3>API密钥管理</h3>
        <el-button type="primary" size="small" @click="showCreateKeyDialog">创建密钥</el-button>
      </div>
      <el-table :data="apiKeys" stripe style="width: 100%">
        <el-table-column prop="name" label="名称" width="150" />
        <el-table-column prop="key_prefix" label="密钥前缀" width="120" />
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'danger'" size="small">
              {{ row.status === 'active' ? '有效' : '已吊销' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="scopes" label="权限范围" width="120" />
        <el-table-column prop="rate_limit" label="频率限制(次/分)" width="140" />
        <el-table-column prop="total_calls" label="总调用次数" width="120" />
        <el-table-column prop="last_used_at" label="最后使用" width="180">
          <template #default="{ row }">
            {{ row.last_used_at ? new Date(row.last_used_at).toLocaleString() : '-' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'active'"
              type="danger"
              size="small"
              text
              @click="revokeKey(row.id)"
            >
              吊销
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="section-header" style="margin-top: 24px;">
        <h3>API端点列表</h3>
      </div>
      <el-table :data="apiEndpoints" stripe style="width: 100%">
        <el-table-column prop="method" label="方法" width="80">
          <template #default="{ row }">
            <el-tag :type="getMethodTagType(row.method)" size="small">{{ row.method }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="path" label="端点" width="220" />
        <el-table-column prop="summary" label="说明" />
        <el-table-column prop="category" label="类别" width="100" />
      </el-table>
    </div>

    <!-- 插件市场 -->
    <div v-if="activeTab === 'pluginMarket'" class="tab-content">
      <div class="section-header">
        <h3>插件市场</h3>
        <div class="filter-bar">
          <el-select v-model="pluginCategory" placeholder="类别" clearable size="small" style="width: 120px;" @change="loadMarketPlugins">
            <el-option label="行业模块" value="industry" />
            <el-option label="工具插件" value="utility" />
            <el-option label="集成插件" value="integration" />
            <el-option label="数据源" value="data_source" />
            <el-option label="可视化" value="visualization" />
          </el-select>
          <el-input v-model="pluginKeyword" placeholder="搜索插件" size="small" style="width: 200px; margin-left: 8px;" clearable @keyup.enter="loadMarketPlugins" />
          <el-button type="primary" size="small" @click="loadMarketPlugins">搜索</el-button>
        </div>
      </div>
      <el-table :data="marketPlugins" stripe style="width: 100%">
        <el-table-column prop="display_name" label="名称" width="180" />
        <el-table-column prop="description" label="描述" />
        <el-table-column prop="category" label="类别" width="100">
          <template #default="{ row }">
            {{ getCategoryLabel(row.category) }}
          </template>
        </el-table-column>
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="author" label="作者" width="120" />
        <el-table-column prop="download_count" label="下载量" width="90" />
        <el-table-column prop="rating_score" label="评分" width="80" />
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" text @click="installPlugin(row)">安装</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="section-header" style="margin-top: 24px;">
        <h3>已安装插件</h3>
      </div>
      <el-table :data="installedPlugins" stripe style="width: 100%">
        <el-table-column prop="plugin_name" label="插件名称" width="180" />
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'installed' ? 'success' : 'info'" size="small">
              {{ row.status === 'installed' ? '已安装' : '已卸载' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="installed_at" label="安装时间" width="180">
          <template #default="{ row }">
            {{ row.installed_at ? new Date(row.installed_at).toLocaleString() : '-' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'installed'"
              type="danger"
              size="small"
              text
              @click="uninstallPlugin(row)"
            >
              卸载
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 租户管理 -->
    <div v-if="activeTab === 'tenantManage'" class="tab-content">
      <div class="section-header">
        <h3>租户管理</h3>
        <el-button type="primary" size="small" @click="showCreateTenantDialog">创建租户</el-button>
      </div>
      <el-table :data="tenants" stripe style="width: 100%">
        <el-table-column prop="name" label="租户名称" width="150" />
        <el-table-column prop="code" label="编码" width="120" />
        <el-table-column prop="tier" label="层级" width="100">
          <template #default="{ row }">
            <el-tag :type="getTierTagType(row.tier)" size="small">{{ getTierLabel(row.tier) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="80">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'warning'" size="small">
              {{ row.status === 'active' ? '正常' : '暂停' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="contact_name" label="联系人" width="100" />
        <el-table-column prop="max_api_keys" label="最大密钥数" width="110" />
        <el-table-column prop="max_plugins" label="最大插件数" width="110" />
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text @click="viewTenantQuotas(row.id)">配额</el-button>
            <el-button
              v-if="row.status === 'active'"
              type="warning"
              size="small"
              text
              @click="suspendTenant(row.id)"
            >
              暂停
            </el-button>
            <el-button
              v-if="row.status === 'suspended'"
              type="success"
              size="small"
              text
              @click="resumeTenant(row.id)"
            >
              恢复
            </el-button>
            <el-button type="primary" size="small" text @click="generateBilling(row.id)">出账</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="section-header" style="margin-top: 24px;">
        <h3>租户层级定价</h3>
      </div>
      <el-row :gutter="16">
        <el-col :span="6" v-for="(tier, key) in tierInfo" :key="key">
          <el-card class="tier-card" :class="{ 'tier-active': key === 'professional' }">
            <div class="tier-name">{{ tier.label }}</div>
            <div class="tier-desc">{{ tier.description }}</div>
            <div class="tier-price">
              <span v-if="tier.pricing.monthly_fee > 0">{{ tier.pricing.monthly_fee }}元/月</span>
              <span v-else>免费</span>
            </div>
            <div class="tier-quotas">
              <div>API调用: {{ tier.quotas.api_calls?.limit === -1 ? '无限' : tier.quotas.api_calls?.limit?.toLocaleString() }}/月</div>
              <div>文档处理: {{ tier.quotas.documents?.limit === -1 ? '无限' : tier.quotas.documents?.limit?.toLocaleString() }}/月</div>
              <div>存储空间: {{ tier.quotas.storage?.limit === -1 ? '无限' : (tier.quotas.storage?.limit / 1024).toFixed(0) + 'GB' }}/月</div>
            </div>
          </el-card>
        </el-col>
      </el-row>
    </div>

    <!-- 行业模块SDK -->
    <div v-if="activeTab === 'sdkModules'" class="tab-content">
      <div class="section-header">
        <h3>已注册行业模块</h3>
        <el-button size="small" @click="healthCheckModules">健康检查</el-button>
      </div>
      <el-table :data="sdkModules" stripe style="width: 100%">
        <el-table-column prop="name" label="模块名称" width="150" />
        <el-table-column prop="display_name" label="展示名称" width="150" />
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="category" label="类别" width="100" />
        <el-table-column prop="industry" label="行业" width="100" />
        <el-table-column prop="description" label="描述" />
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" text @click="viewModuleDetail(row.name)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-dialog v-model="moduleDetailVisible" :title="moduleDetail?.display_name || '模块详情'" width="600px">
        <div v-if="moduleDetail" class="module-detail">
          <el-descriptions :column="2" border>
            <el-descriptions-item label="模块名称">{{ moduleDetail.name }}</el-descriptions-item>
            <el-descriptions-item label="版本">{{ moduleDetail.version }}</el-descriptions-item>
            <el-descriptions-item label="类别">{{ moduleDetail.category }}</el-descriptions-item>
            <el-descriptions-item label="行业">{{ moduleDetail.industry }}</el-descriptions-item>
            <el-descriptions-item label="描述" :span="2">{{ moduleDetail.description }}</el-descriptions-item>
          </el-descriptions>
          <h4 style="margin-top: 16px;">能力列表</h4>
          <el-table :data="moduleDetail.capabilities || []" stripe size="small">
            <el-table-column prop="name" label="能力名称" width="150" />
            <el-table-column prop="description" label="描述" />
          </el-table>
        </div>
      </el-dialog>
    </div>

    <!-- 创建API密钥对话框 -->
    <el-dialog v-model="createKeyVisible" title="创建API密钥" width="500px">
      <el-form :model="keyForm" label-width="100px">
        <el-form-item label="密钥名称" required>
          <el-input v-model="keyForm.name" placeholder="请输入密钥名称" />
        </el-form-item>
        <el-form-item label="权限范围">
          <el-input v-model="keyForm.scopes" placeholder="read,write" />
        </el-form-item>
        <el-form-item label="频率限制">
          <el-input-number v-model="keyForm.rate_limit" :min="1" :max="10000" />
          <span style="margin-left: 8px;">次/分钟</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createKeyVisible = false">取消</el-button>
        <el-button type="primary" @click="createApiKey">创建</el-button>
      </template>
    </el-dialog>

    <!-- 创建租户对话框 -->
    <el-dialog v-model="createTenantVisible" title="创建租户" width="500px">
      <el-form :model="tenantForm" label-width="100px">
        <el-form-item label="租户名称" required>
          <el-input v-model="tenantForm.name" placeholder="请输入租户名称" />
        </el-form-item>
        <el-form-item label="租户编码" required>
          <el-input v-model="tenantForm.code" placeholder="唯一标识，如 company_a" />
        </el-form-item>
        <el-form-item label="租户层级">
          <el-select v-model="tenantForm.tier" style="width: 100%;">
            <el-option label="免费版" value="free" />
            <el-option label="标准版" value="standard" />
            <el-option label="专业版" value="professional" />
            <el-option label="企业版" value="enterprise" />
          </el-select>
        </el-form-item>
        <el-form-item label="联系人">
          <el-input v-model="tenantForm.contact_name" />
        </el-form-item>
        <el-form-item label="联系邮箱">
          <el-input v-model="tenantForm.contact_email" />
        </el-form-item>
        <el-form-item label="联系电话">
          <el-input v-model="tenantForm.contact_phone" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createTenantVisible = false">取消</el-button>
        <el-button type="primary" @click="createTenant">创建</el-button>
      </template>
    </el-dialog>

    <!-- 配额详情对话框 -->
    <el-dialog v-model="quotaVisible" title="租户配额" width="600px">
      <el-table :data="tenantQuotas" stripe>
        <el-table-column prop="quota_type" label="配额类型" width="120" />
        <el-table-column prop="quota_limit" label="配额上限" width="120">
          <template #default="{ row }">
            {{ row.quota_limit === -1 ? '无限' : row.quota_limit.toLocaleString() }}
          </template>
        </el-table-column>
        <el-table-column prop="quota_used" label="已使用" width="120" />
        <el-table-column label="使用率" width="150">
          <template #default="{ row }">
            <el-progress
              :percentage="row.quota_limit > 0 ? Math.min(100, Math.round(row.quota_used / row.quota_limit * 100)) : 0"
              :color="getUsageColor(row.quota_limit > 0 ? row.quota_used / row.quota_limit : 0)"
            />
          </template>
        </el-table-column>
        <el-table-column prop="period" label="周期" width="80" />
      </el-table>
    </el-dialog>

    <!-- 新创建密钥展示 -->
    <el-dialog v-model="newKeyVisible" title="API密钥已创建" width="500px">
      <el-alert type="warning" :closable="false" style="margin-bottom: 16px;">
        请妥善保管API密钥，创建后仅显示一次
      </el-alert>
      <el-input v-model="newKeyValue" readonly type="textarea" :rows="3" />
      <template #footer>
        <el-button type="primary" @click="newKeyVisible = false">我已保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'

const activeTab = ref('apiKeys')
const apiKeys = ref([])
const apiEndpoints = ref([])
const marketPlugins = ref([])
const installedPlugins = ref([])
const tenants = ref([])
const tierInfo = ref({})
const sdkModules = ref([])
const pluginCategory = ref('')
const pluginKeyword = ref('')

const createKeyVisible = ref(false)
const createTenantVisible = ref(false)
const newKeyVisible = ref(false)
const quotaVisible = ref(false)
const moduleDetailVisible = ref(false)
const newKeyValue = ref('')
const moduleDetail = ref(null)
const tenantQuotas = ref([])

const keyForm = ref({
  name: '',
  scopes: 'read',
  rate_limit: 100,
})

const tenantForm = ref({
  name: '',
  code: '',
  tier: 'free',
  contact_name: '',
  contact_email: '',
  contact_phone: '',
})

const currentTenantId = ref('')

function onTabChange(tab) {
  if (tab === 'apiKeys') {
    loadApiEndpoints()
  } else if (tab === 'pluginMarket') {
    loadMarketPlugins()
  } else if (tab === 'tenantManage') {
    loadTenants()
    loadTierInfo()
  } else if (tab === 'sdkModules') {
    loadSdkModules()
  }
}

async function loadApiEndpoints() {
  try {
    const res = await axios.get('/api/platform/api-endpoints')
    if (res.data.code === 200) {
      apiEndpoints.value = res.data.data
    }
  } catch (e) {
    console.error('Load API endpoints failed:', e)
  }
}

async function loadMarketPlugins() {
  try {
    const params = {}
    if (pluginCategory.value) params.category = pluginCategory.value
    if (pluginKeyword.value) params.keyword = pluginKeyword.value
    const res = await axios.get('/api/platform/plugins/market', { params })
    if (res.data.code === 200) {
      marketPlugins.value = res.data.data.plugins || []
    }
  } catch (e) {
    console.error('Load market plugins failed:', e)
  }
}

async function loadTenants() {
  try {
    const res = await axios.get('/api/platform/tenants')
    if (res.data.code === 200) {
      tenants.value = res.data.data.tenants || []
    }
  } catch (e) {
    console.error('Load tenants failed:', e)
  }
}

async function loadTierInfo() {
  try {
    const res = await axios.get('/api/platform/tiers')
    if (res.data.code === 200) {
      tierInfo.value = res.data.data.tiers || {}
    }
  } catch (e) {
    console.error('Load tier info failed:', e)
  }
}

async function loadSdkModules() {
  try {
    const res = await axios.get('/api/platform/sdk/modules')
    if (res.data.code === 200) {
      sdkModules.value = res.data.data || []
    }
  } catch (e) {
    console.error('Load SDK modules failed:', e)
  }
}

function showCreateKeyDialog() {
  keyForm.value = { name: '', scopes: 'read', rate_limit: 100 }
  createKeyVisible.value = true
}

async function createApiKey() {
  if (!keyForm.value.name) {
    ElMessage.warning('请输入密钥名称')
    return
  }
  if (!currentTenantId.value) {
    ElMessage.warning('请先创建租户')
    return
  }
  try {
    const res = await axios.post('/api/platform/api-keys', {
      tenant_id: currentTenantId.value,
      ...keyForm.value,
    })
    if (res.data.code === 200) {
      createKeyVisible.value = false
      newKeyValue.value = res.data.data.key
      newKeyVisible.value = true
      ElMessage.success('API密钥创建成功')
    } else {
      ElMessage.error(res.data.message || '创建失败')
    }
  } catch (e) {
    ElMessage.error('创建API密钥失败')
  }
}

async function revokeKey(keyId) {
  try {
    await ElMessageBox.confirm('确定要吊销此API密钥吗？吊销后无法恢复', '确认吊销', { type: 'warning' })
    const res = await axios.delete(`/api/platform/api-keys/${keyId}`)
    if (res.data.code === 200) {
      ElMessage.success('API密钥已吊销')
    } else {
      ElMessage.error(res.data.message || '吊销失败')
    }
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('吊销API密钥失败')
    }
  }
}

function showCreateTenantDialog() {
  tenantForm.value = { name: '', code: '', tier: 'free', contact_name: '', contact_email: '', contact_phone: '' }
  createTenantVisible.value = true
}

async function createTenant() {
  if (!tenantForm.value.name || !tenantForm.value.code) {
    ElMessage.warning('请填写租户名称和编码')
    return
  }
  try {
    const res = await axios.post('/api/platform/tenants', tenantForm.value)
    if (res.data.code === 200) {
      currentTenantId.value = res.data.data.tenant_id
      createTenantVisible.value = false
      ElMessage.success('租户创建成功')
      loadTenants()
    } else {
      ElMessage.error(res.data.message || '创建失败')
    }
  } catch (e) {
    ElMessage.error('创建租户失败')
  }
}

async function suspendTenant(tenantId) {
  try {
    await ElMessageBox.confirm('确定要暂停此租户吗？', '确认暂停', { type: 'warning' })
    const res = await axios.post(`/api/platform/tenants/${tenantId}/suspend`)
    if (res.data.code === 200) {
      ElMessage.success('租户已暂停')
      loadTenants()
    }
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('暂停租户失败')
    }
  }
}

async function resumeTenant(tenantId) {
  try {
    const res = await axios.post(`/api/platform/tenants/${tenantId}/resume`)
    if (res.data.code === 200) {
      ElMessage.success('租户已恢复')
      loadTenants()
    }
  } catch (e) {
    ElMessage.error('恢复租户失败')
  }
}

async function viewTenantQuotas(tenantId) {
  try {
    const res = await axios.get(`/api/platform/tenants/${tenantId}/quotas`)
    if (res.data.code === 200) {
      tenantQuotas.value = res.data.data.quotas || []
      quotaVisible.value = true
    }
  } catch (e) {
    ElMessage.error('获取配额失败')
  }
}

async function generateBilling(tenantId) {
  try {
    const res = await axios.post(`/api/platform/tenants/${tenantId}/billing`)
    if (res.data.code === 200) {
      ElMessage.success(`账单已生成，总金额: ${res.data.data.total_amount}元`)
    } else {
      ElMessage.error(res.data.message || '生成账单失败')
    }
  } catch (e) {
    ElMessage.error('生成账单失败')
  }
}

async function installPlugin(plugin) {
  if (!currentTenantId.value) {
    ElMessage.warning('请先创建租户')
    return
  }
  try {
    const res = await axios.post('/api/platform/plugins/install', {
      tenant_id: currentTenantId.value,
      plugin_id: plugin.id,
    })
    if (res.data.code === 200) {
      ElMessage.success('插件安装成功')
    } else {
      ElMessage.error(res.data.message || '安装失败')
    }
  } catch (e) {
    ElMessage.error('安装插件失败')
  }
}

async function uninstallPlugin(installation) {
  try {
    const res = await axios.post('/api/platform/plugins/uninstall', {
      tenant_id: installation.tenant_id,
      plugin_id: installation.plugin_id,
    })
    if (res.data.code === 200) {
      ElMessage.success('插件已卸载')
    }
  } catch (e) {
    ElMessage.error('卸载插件失败')
  }
}

async function healthCheckModules() {
  try {
    const res = await axios.get('/api/platform/sdk/modules/health')
    if (res.data.code === 200) {
      const results = res.data.data
      const unhealthy = Object.values(results).filter(r => r.status !== 'healthy')
      if (unhealthy.length === 0) {
        ElMessage.success('所有模块健康')
      } else {
        ElMessage.warning(`${unhealthy.length}个模块异常`)
      }
    }
  } catch (e) {
    ElMessage.error('健康检查失败')
  }
}

async function viewModuleDetail(name) {
  try {
    const res = await axios.get(`/api/platform/sdk/modules/${name}`)
    if (res.data.code === 200) {
      moduleDetail.value = res.data.data
      moduleDetailVisible.value = true
    }
  } catch (e) {
    ElMessage.error('获取模块详情失败')
  }
}

function getMethodTagType(method) {
  const map = { GET: 'success', POST: 'primary', PUT: 'warning', DELETE: 'danger' }
  return map[method] || 'info'
}

function getCategoryLabel(category) {
  const map = { industry: '行业模块', utility: '工具插件', integration: '集成插件', data_source: '数据源', visualization: '可视化' }
  return map[category] || category
}

function getTierLabel(tier) {
  const map = { free: '免费版', standard: '标准版', professional: '专业版', enterprise: '企业版' }
  return map[tier] || tier
}

function getTierTagType(tier) {
  const map = { free: 'info', standard: 'primary', professional: 'warning', enterprise: 'danger' }
  return map[tier] || 'info'
}

function getUsageColor(rate) {
  if (rate > 0.9) return '#F56C6C'
  if (rate > 0.7) return '#E6A23C'
  return '#67C23A'
}

onMounted(() => {
  loadApiEndpoints()
})
</script>

<style scoped>
.platform-container {
  padding: 24px;
  max-width: 1400px;
  margin: 0 auto;
}

.page-header {
  margin-bottom: 20px;
}

.page-header h2 {
  margin: 0 0 4px 0;
  font-size: 22px;
  font-weight: 600;
}

.page-desc {
  color: var(--el-text-color-secondary);
  font-size: 14px;
  margin: 0;
}

.tab-content {
  margin-top: 20px;
}

.section-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.section-header h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}

.filter-bar {
  display: flex;
  align-items: center;
}

.tier-card {
  text-align: center;
  margin-bottom: 16px;
}

.tier-card.tier-active {
  border-color: var(--el-color-primary);
}

.tier-name {
  font-size: 18px;
  font-weight: 600;
  margin-bottom: 8px;
}

.tier-desc {
  color: var(--el-text-color-secondary);
  font-size: 13px;
  margin-bottom: 12px;
}

.tier-price {
  font-size: 20px;
  font-weight: 700;
  color: var(--el-color-primary);
  margin-bottom: 12px;
}

.tier-quotas {
  font-size: 13px;
  color: var(--el-text-color-regular);
  text-align: left;
}

.tier-quotas div {
  margin-bottom: 4px;
}

.module-detail {
  padding: 8px 0;
}
</style>
