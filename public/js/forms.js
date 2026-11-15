/* Небольшие улучшения обычных форм; серверные формы работают и без JavaScript. */
import { t } from './i18n.js'
import { escapeHtml as h } from './utils.js'

export function enhanceForms() {
  const submitted = new Map()
  const confirmed = new WeakSet()
  const checkoutControls = new Map()
  let confirmation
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
    document.querySelectorAll('[data-confirm-button]').forEach(button => {
      if (button.closest('form')?.getAttribute('aria-busy') !== 'true') button.disabled = false
    })
  }

  function showConfirmation(form, submitter) {
    if (confirmation?.open) return
    const previous = document.activeElement
    const previousOverflow = document.body.style.overflow
    const dialog = document.createElement('dialog')
    confirmation = dialog
    dialog.className = 'dialog confirmation-dialog'
    dialog.setAttribute('aria-labelledby', 'confirm-title')
    dialog.innerHTML = `<div class="dialog-surface"><h2 id="confirm-title">${h(form.dataset.confirmTitle)}</h2><p>${h(form.dataset.confirmText)}</p><div class="confirmation-actions"><button type="button" class="secondary-button" data-confirm-cancel>${h(t('Отмена'))}</button><button type="button" class="danger-button" data-confirm-accept>${h(t('Удалить'))}</button></div></div>`
    dialog.addEventListener('close', () => {
      if (confirmation === dialog) confirmation = null
      dialog.remove()
      document.body.style.overflow = previousOverflow
      if (previous?.isConnected) previous.focus({ preventScroll: true })
    }, { once: true })
    dialog.querySelector('[data-confirm-cancel]').addEventListener('click', () => dialog.close())
    dialog.querySelector('[data-confirm-accept]').addEventListener('click', () => {
      dialog.close()
      confirmed.add(form)
      form.requestSubmit(submitter?.isConnected ? submitter : undefined)
    })
    document.body.append(dialog)
    document.body.style.overflow = 'hidden'
    dialog.showModal()
    dialog.querySelector('[data-confirm-cancel]').focus()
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
    if (form.dataset.confirmTitle && !confirmed.has(form)) {
      event.preventDefault()
      showConfirmation(form, event.submitter)
      return
    }
    confirmed.delete(form)
    const button = event.submitter || form.querySelector('button:not([type="button"])')
    if (!button) return
    submitted.set(form, { button, content: button.innerHTML })
    button.disabled = true
    button.textContent = form.dataset.submittingLabel || t('Сохраняем…')
    form.setAttribute('aria-busy', 'true')
    if (new URL(form.action, location.origin).pathname === '/orders') {
      document.querySelectorAll('form[data-cart-add], form[data-cart-update], form[data-cart-remove]').forEach(cartForm => {
        cartForm.querySelectorAll('button, input:not([type="hidden"])').forEach(control => {
          checkoutControls.set(control, control.disabled)
          control.disabled = true
        })
      })
    }
  })

  // При возврате браузером к странице форма снова должна быть доступна.
  window.addEventListener('pageshow', () => {
    for (const [form, { button, content }] of submitted) {
      button.disabled = false
      button.innerHTML = content
      form.removeAttribute('aria-busy')
    }
    submitted.clear()
    for (const [control, disabled] of checkoutControls) control.disabled = disabled
    checkoutControls.clear()
    refresh()
  })
  refresh()
  return { refresh }
}
