import type { ConnectionStatus, ModelSetupStatus, ModelSetupVerification } from '@/lib/studio-setup-api'
import { setupCopy } from './setup-copy'

export type ModelConnectionCopy = {
  title: string
  description: string
  provider: string
  model: string
  modelHint: string
  customModelHint: string
  keyLabel: string
  optionalKeyLabel: string
  getKey: string
  savedConnections: string
  useSaved: (label: string) => string
  useNewKey: string
  noKeyNeeded: string
  savedKeyHidden: string
  savedMissingKey: string
  advanced: string
  hideAdvanced: string
  officialAddress: string
  officialAddressHint: string
  localModels: string
  scan: string
  scanning: string
  localTools: string
  costNotice: string
  localCostNotice: string
  testAndConnect: string
  testing: string
  saving: string
  retrySave: string
  notNow: string
  loading: string
  loadFailed: string
  retry: string
  permissionDenied: string
  noProviders: string
  connected: string
  saveFailed: string
  readbackFailed: string
  testFailed: string
  alreadySaved?: string
  providerAddressMissing: string
  baseUrl: string
  baseUrlPlaceholder: string
  baseUrlHint: string
  statuses: Record<ConnectionStatus, string>
}

export function modelConnectionCopy(zh: boolean): ModelConnectionCopy {
  const connectionCopy = setupCopy[zh ? 'zh' : 'en']
  if (zh) {
    return {
      title: '连接学习助手',
      description: '讲解这道题需要连接 AI。你也可以继续看讲义、做示例题。',
      provider: '服务商',
      model: '模型',
      modelHint: '已预填一个推荐模型，可随时改成服务商支持的其它模型。',
      customModelHint: '请填写该服务商支持的模型名称（必填）',
      keyLabel: 'API 密钥',
      optionalKeyLabel: 'API 密钥（本地服务要求时填写）',
      getKey: '获取密钥',
      savedConnections: '使用已保存的连接',
      useSaved: label => `使用已保存的连接：${label}`,
      useNewKey: '使用新的密钥',
      noKeyNeeded: '本地模型无需 API 密钥。',
      savedKeyHidden: '将使用服务端保存的密钥，不会在这里显示。',
      savedMissingKey: '这条已保存的连接没有可用密钥，请改用新的密钥。',
      advanced: '高级设置',
      hideAdvanced: '收起高级设置',
      officialAddress: '官方地址',
      officialAddressHint: '内置服务默认使用官方地址，无需填写。如需其它地址，请选择“自定义（OpenAI 兼容）”。',
      localModels: '检测本机模型',
      scan: '检测已安装模型',
      scanning: '正在检测本机…',
      localTools: '此模型支持工具调用',
      costNotice: '测试会发送一条短消息确认连接，可能产生少量费用；不会发送你的问题、讲义或资料。',
      localCostNotice: '测试只向本机模型服务发送一条短消息，不会发送你的问题、讲义或资料。',
      testAndConnect: '测试并连接',
      testing: '正在测试…',
      saving: '正在连接…',
      retrySave: '重试保存',
      notNow: '稍后再说',
      loading: '正在读取连接状态…',
      loadFailed: '暂时无法读取连接状态。请检查网络或后端服务后重试。',
      retry: '重试',
      permissionDenied: '当前学习账号的模型连接由管理员统一管理，不能在这里修改。你仍可继续看讲义、做示例题。',
      noProviders: '暂时没有可用的服务商列表。请稍后重试。',
      connected: '已连接，可以发送',
      saveFailed: '连接测试已通过，但保存失败。你的设置仍在，请重试保存。',
      readbackFailed: '保存后回读的模型与测试时不一致，请重试保存。',
      testFailed: '连接测试没有通过。你的填写已保留，可以修改后重试。',
      providerAddressMissing: '请填写接口地址（通常以 /v1 结尾）。',
      baseUrl: '接口地址',
      baseUrlPlaceholder: 'https://api.example.com/v1',
      baseUrlHint: 'OpenAI 兼容端点通常以 /v1 结尾。修改域名会要求重新填写密钥。',
      statuses: connectionCopy.statuses,
    }
  }
  return {
    title: 'Connect your learning assistant',
    description: 'Explaining this question needs an AI connection. You can keep reading the handout or try practice examples.',
    provider: 'Provider',
    model: 'Model',
    modelHint: 'A recommended model is filled in; you can change it to any model your provider supports.',
    customModelHint: 'Enter the model name supported by this provider (required).',
    keyLabel: 'API key',
    optionalKeyLabel: 'API key (if your local server requires one)',
    getKey: 'Get API key',
    savedConnections: 'Use a saved connection',
    useSaved: label => `Use saved connection: ${label}`,
    useNewKey: 'Use a new key',
    noKeyNeeded: 'Local models do not need an API key.',
    savedKeyHidden: 'Uses the key saved on the server; it is never shown here.',
    savedMissingKey: 'This saved connection has no usable key. Use a new key instead.',
    advanced: 'Advanced settings',
    hideAdvanced: 'Hide advanced settings',
    officialAddress: 'Official address',
    officialAddressHint: 'Built-in providers use their official address; nothing to fill in. For another address, choose “Custom (OpenAI-compatible)”.',
    localModels: 'Check local models',
    scan: 'Detect installed models',
    scanning: 'Checking this computer…',
    localTools: 'This model supports tool calling',
    costNotice: 'Testing sends one short message to check the connection and may incur a small charge. Your question, handouts and materials are not sent.',
    localCostNotice: 'Testing sends one short message to the local model server. Your question, handouts and materials are not sent.',
    testAndConnect: 'Test and connect',
    testing: 'Testing…',
    saving: 'Connecting…',
    retrySave: 'Retry save',
    notNow: 'Not now',
    loading: 'Checking connection status…',
    loadFailed: 'Could not read the connection status. Check your network or backend, then retry.',
    retry: 'Retry',
    permissionDenied: 'Model connections for this learning account are managed by an administrator and cannot be changed here. You can keep reading handouts or try practice examples.',
    noProviders: 'No providers are available right now. Try again later.',
    connected: 'Connected — ready to send',
    saveFailed: 'The connection test passed, but saving failed. Your settings are still here; retry saving.',
    readbackFailed: 'The saved model does not match what was tested. Retry saving.',
    testFailed: 'The connection test did not pass. Your entries are kept; adjust them and try again.',
    providerAddressMissing: 'Enter an endpoint address (usually ending in /v1).',
    baseUrl: 'Base URL',
    baseUrlPlaceholder: 'https://api.example.com/v1',
    baseUrlHint: 'OpenAI-compatible endpoints usually end in /v1. Changing the domain requires a new key.',
    statuses: connectionCopy.statuses,
  }
}

export function modelSetupStatusLabel(status: ModelSetupStatus, zh: boolean): string {
  const labels: Record<ModelSetupStatus, [string, string]> = {
    not_configured: ['尚未连接模型', 'No model connected'],
    saved_unverified: ['已保存，尚未验证', 'Saved, not verified yet'],
    verified: ['已验证', 'Verified'],
    connection_failed: ['连接失败', 'Connection failed'],
    permission_denied: ['权限不足', 'Not permitted'],
    read_failed: ['状态读取失败', 'Could not read status'],
  }
  return labels[status][zh ? 0 : 1]
}

export function modelSetupStatusDescription(status: ModelSetupStatus, zh: boolean): string {
  const texts: Record<ModelSetupStatus, [string, string]> = {
    not_configured: [
      '还没有连接模型。需要 AI 讲解时再连接即可；你也可以继续看讲义、做示例题。',
      'No model is connected yet. Connect one when you need AI help; you can keep reading handouts or try practice examples.',
    ],
    saved_unverified: [
      '连接已保存，但还没有验证。未验证不等于必须重新填写密钥，可以直接测试连接。',
      'The connection is saved but not verified yet. Unverified does not mean you must re-enter the key; you can test the connection directly.',
    ],
    verified: ['模型已通过连接测试。', 'The model passed its connection test.'],
    connection_failed: [
      '上次连接测试没有通过。已保存的设置仍在，无需重新填写密钥；可以检查后重试测试。',
      'The last connection test failed. Your saved settings are still here and you do not need to re-enter the key; check and test again.',
    ],
    permission_denied: [
      '当前账号无权使用或修改模型连接，模型由管理员统一分配。',
      'This account cannot use or change model connections; a model is assigned by an administrator.',
    ],
    read_failed: [
      '暂时无法读取连接状态。你的已保存设置不受影响，可以重试。',
      'Could not read the connection status right now. Your saved settings are unaffected; you can retry.',
    ],
  }
  return texts[status][zh ? 0 : 1]
}

export function modelVerificationLabel(value: ModelSetupVerification, zh: boolean): string {
  if (value === 'verified') return zh ? '已验证' : 'Verified'
  if (value === 'failed') return zh ? '测试失败' : 'Test failed'
  return zh ? '未验证' : 'Not verified'
}
