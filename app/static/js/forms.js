/* Небольшие улучшения обычных форм; серверные формы работают и без JavaScript. */
import { t } from './i18n.js'

export function enhanceForms() {
  const submitted = new Map()
  const storageKey = 'iriy.catalog-return.v1'

  function catalogReturn() {
    try {
      const url = new URL(sessionStorage.getItem(storageKey) || '/catalog', location.origin)
      if (url.origin === location.origin && url.pathname === '/catalog' && url.href.length < 2500)
        return url.pathname + url.search + url.hash
    } catch { /* История фильтров необязательна. */ }
    return '/catalog'
  }

  function refresh() {
    if (location.pathname === '/catalog') {
      try { sessionStorage.setItem(storageKey, location.pathname + location.search + location.hash) } catch { /* optional */ }
    }
    document.querySelectorAll('[data-catalog-return]').forEach(link => { link.href = catalogReturn() })
  }

  document.addEventListener('click', event => {
    const toggle = event.target.closest('[data-password-toggle]')
    if (toggle) {
      const input = document.getElementById(toggle.getAttribute('aria-controls'))
      if (!input) return
      const show = input.type === 'password'
      input.type = show ? 'text' : 'password'
      toggle.setAttribute('aria-pressed', String(show))
      toggle.textContent = t(show ? 'Скрыть пароль' : 'Показать пароль')
    }
    const product = event.target.closest('.study-card a[href^="/products/"]')
    if (product && location.pathname === '/catalog') {
      try {
        const card = product.closest('.study-card')
        sessionStorage.setItem(storageKey, location.pathname + location.search + (card.id ? '#' + card.id : ''))
      } catch { /* optional */ }
    }
  })

  document.addEventListener('submit', event => {
    const form = event.target
    if (event.defaultPrevented || !form.matches('form[data-submit-once]')) return
    if (submitted.has(form)) { event.preventDefault(); return }
    const button = event.submitter || form.querySelector('button:not([type="button"])')
    if (!button) return
    submitted.set(form, { button, content: button.innerHTML })
    button.disabled = true
    button.textContent = form.dataset.submittingLabel || t('Сохраняем…')
    form.setAttribute('aria-busy', 'true')
  })

  // При возврате браузером к странице форма снова должна быть доступна.
  window.addEventListener('pageshow', () => {
    for (const [form, { button, content }] of submitted) {
      button.disabled = false
      button.innerHTML = content
      form.removeAttribute('aria-busy')
    }
    submitted.clear()
    refresh()
  })
  refresh()
  return { refresh }
}
