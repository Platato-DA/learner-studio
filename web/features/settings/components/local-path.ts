/** Keep account names out of diagnostics and default folder labels. */
export function shortenHomePaths(value: string) {
  return value.replace(/(?:\/(?:Users|home)\/|[A-Z]:[\\/]Users[\\/])[^\\/\r\n]+(?=[\\/]|$)/gi, '~')
}

export function folderPreview(path: string) {
  const short = shortenHomePaths(path)
  const parts = short.split(/[\\/]/).filter(Boolean)
  if (parts.length === 0) return short
  if (parts[0] === '~' && parts.length <= 3) return parts.join('/')
  return (parts[0] === '~' ? '~/…/' : '…/') + parts[parts.length - 1]
}
