type Copy = (zh: string, en: string) => string

export function outputFailure(code: string | undefined, copy: Copy) {
  switch (code) {
    case 'empty_note': return copy('请填写笔记正文。', 'Enter the note text.')
    case 'stale_version': return copy('资料已更新，请刷新后重新选择。', 'The source changed. Refresh and select it again.')
    case 'model_unavailable': return copy('尚未连接可用模型。', 'Connect a model to generate this output.')
    case 'model_timeout': return copy('模型没有及时回复，请重试。', 'The model timed out. Try again.')
    case 'model_error': return copy('模型服务未能完成请求，请检查连接后重试。', 'The model request failed. Check the connection and retry.')
    case 'invalid_model_response': return copy('模型返回的内容不完整，请重新生成。', 'The model returned incomplete content. Generate again.')
    case 'unverified_answer':
    case 'unverified_output': return copy('生成的内容未能核对到原文，请重新生成。', 'The output could not be verified against the original. Generate again.')
    case 'material_unreadable': return copy('还没有读到正文，请查看资料状态。', 'No source text could be read. Check the materials.')
    case 'no_evidence': return copy('所选资料没有可核实的内容。', 'The selected sources have no verifiable content.')
    default: return copy('暂时无法生成，请重试。', 'Generation is unavailable. Try again.')
  }
}
