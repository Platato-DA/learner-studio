/**
 * Settings "Test model" failures are shown to learners, never as raw SDK
 * payloads. Provider errors arrive as HTTP statuses, exception text or English
 * dictionaries such as `[custom] Error: {'message': 'Incorrect API key...'}`.
 * Map them to the same stable, actionable copy the chat composer uses.
 */
export type ModelTestErrorOptions = {
  code?: unknown
  status?: unknown
  zh?: boolean
}

type FailureKind =
  | "auth_failed"
  | "permission_denied"
  | "model_not_found"
  | "timeout"
  | "quota_exceeded"
  | "rate_limited"
  | "provider_unavailable"
  | "provider_transport"
  | "llm_not_configured"
  | "unknown"

const COPY: Record<FailureKind, { zh: string; en: string }> = {
  auth_failed: {
    zh: "模型服务拒绝了当前密钥，请检查模型设置中的 API 密钥后重新测试。",
    en: "The model provider rejected the configured credentials. Check the API key in Settings, then test again.",
  },
  permission_denied: {
    zh: "当前账号没有模型使用权限，请联系管理员。",
    en: "Ask your administrator for permission to use the model.",
  },
  model_not_found: {
    zh: "找不到当前配置的模型，请检查模型名称后重新测试。",
    en: "The configured model was not found. Check the model name in Settings, then test again.",
  },
  timeout: {
    zh: "模型服务响应超时，请检查网络或接口地址后重试。",
    en: "The model provider timed out. Check the network or endpoint, then retry.",
  },
  quota_exceeded: {
    zh: "模型服务额度已用完，请检查模型设置或服务商额度。",
    en: "The model provider quota was reached. Check the model settings or the provider plan.",
  },
  rate_limited: {
    zh: "模型服务暂时限流，请稍后重试。",
    en: "The model provider is rate limiting requests. Retry in a moment.",
  },
  provider_unavailable: {
    zh: "模型服务暂时不可用，请稍后重试。",
    en: "The model provider is temporarily unavailable. Please try again in a moment.",
  },
  provider_transport: {
    zh: "模型服务连接中断，请检查网络或接口地址后重试。",
    en: "The connection to the model provider was interrupted. Check the network or endpoint, then retry.",
  },
  llm_not_configured: {
    zh: "还没有连接模型，请先在设置中连接模型后重试。",
    en: "No model is connected yet. Connect a model in Settings, then test again.",
  },
  unknown: {
    zh: "连接测试没有通过，请检查模型名称、接口地址和密钥后重新测试。",
    en: "The connection test did not pass. Check the model name, endpoint and API key, then test again.",
  },
}

function asCode(value: unknown): string {
  return typeof value === "string" ? value.trim().toLowerCase() : "";
}

function inferFailure(raw: string, code: string, status: unknown): FailureKind {
  const known: FailureKind[] = [
    "auth_failed",
    "permission_denied",
    "model_not_found",
    "timeout",
    "quota_exceeded",
    "rate_limited",
    "provider_unavailable",
    "provider_transport",
    "llm_not_configured",
  ]
  if (known.includes(code as FailureKind)) return code as FailureKind
  const statusNumber = Number(status)
  if (statusNumber === 401) return "auth_failed"
  if (statusNumber === 403) return "permission_denied"
  if (statusNumber === 404) return "model_not_found"
  if (statusNumber === 408) return "timeout"
  if (statusNumber === 429) return /quota|billing/.test(raw) ? "quota_exceeded" : "rate_limited"
  if (statusNumber >= 500 && statusNumber <= 599) return "provider_unavailable"

  const text = raw.toLowerCase()
  if (/permission_denied|permission denied|forbidden after providing credentials/.test(text)) return "permission_denied"
  if (/llm_not_configured|no (?:usable )?(?:chat )?model (?:is )?configured|not configured/.test(text)) return "llm_not_configured"
  if (
    /auth_failed|invalid_api_key|incorrect api key|invalid api key|authentication|unauthorized|invalid x-api-key/.test(text) ||
    /\b401\b/.test(text)
  )
    return "auth_failed"
  if (/\b403\b|forbidden/.test(text)) return "permission_denied"
  if (/model_not_found|model[^.]{0,24}not found|no such model|does not exist|unknown model|\b404\b/.test(text))
    return "model_not_found"
  if (/timeout|timed out|time out|\b408\b/.test(text)) return "timeout"
  if (/quota|insufficient_quota|billing hard limit|exceeded your current quota/.test(text)) return "quota_exceeded"
  if (/rate.?limit|too many requests|\b429\b/.test(text)) return "rate_limited"
  if (/\b5\d\d\b|service unavailable|bad gateway|internal server error|overloaded/.test(text))
    return "provider_unavailable"
  if (/transport|connection (?:reset|refused|interrupted)|network|offline/.test(text))
    return "provider_transport"
  return "unknown"
}

/** A learner-facing failure sentence; raw provider text never leaves here. */
export function formatModelTestError(raw: unknown, options: ModelTestErrorOptions = {}): string {
  const text = typeof raw === "string" ? raw : ""
  const kind = inferFailure(text, asCode(options.code), options.status)
  const copy = COPY[kind]
  return options.zh ? copy.zh : copy.en
}
