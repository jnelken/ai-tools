import type { Register } from 'claude-code'

const RESET = '\x1b[0m'
const BOLD = '\x1b[1m'
const TEAL = '\x1b[38;2;148;226;213m'
const PEACH = '\x1b[38;2;250;179;135m'

// "claude-haiku-4-5-20251001" -> "Haiku 4.5"; "claude-opus-5-5" -> "Opus 5.5"
const friendlyModelName = (id: string): string => {
  const rest = id.replace(/^claude-/, '').replace(/-\d{8}$/, '')
  const [name = '', ...version] = rest.split('-')
  const title = name.charAt(0).toUpperCase() + name.slice(1)

  return version.length > 0 ? `${title} ${version.join('.')}` : title
}

export const register: Register = on => {
  on('ui.render', { component: 'AgentRow' }, ($, e, next) => {
    const { model, name, description, lastRequest } = e.props
    // `effort` is only set when the agent's definition or call named one; a
    // subagent that inherits the session's has none, so fall back to the effort
    // its latest request actually carried (refreshed every few seconds).
    const effort = e.props.effort ?? lastRequest?.effort

    if (!model) {
      return next(e)
    }

    const badge = `🤖 ${BOLD}${TEAL}${friendlyModelName(model)}${RESET}`
    const effortPart = effort === undefined ? '' : ` ${PEACH}⚡${effort}${RESET}`
    const title = name ?? description
    const body = `${badge}${effortPart}${title ? ` · ${title}` : ''}`

    return next({ ...e, props: { ...e.props, body } })
  })
}
