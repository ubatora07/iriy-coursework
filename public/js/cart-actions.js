/* Формы остаются рабочими без JavaScript. Здесь добавляем ответ без перехода страницы. */
import { t } from './i18n.js'

const formsSelector = 'form[data-cart-add], form[data-cart-update], form[data-cart-remove]'
const quantitySelector = '[data-quantity-control] input[name="quantity"]'
const money = value => `${Math.floor(value / 100).toLocaleString('ru-RU')},${String(value % 100).padStart(2, '0')} ₸`

export function createCartActions({ onCartChanged = () => {}, getCommerce = () => ({}) } = {}) {
  const pending = new Map()
  const timers = new Map()
  const buttonStates = new Map()
  const confirmed = new Map()
  const editedLines = new Set()
  let sequence = Promise.resolve()
  let destroyed = false
  let uncertain = false
  let failures = 0
  let openingCheckout = false

  const kind = form => form.hasAttribute('data-cart-add') ? 'add'
    : form.hasAttribute('data-cart-remove') ? 'remove' : 'update'
  const productId = form => form.elements.namedItem('product_id')?.value
    || form.dataset.productId || form.closest('[data-product-id]')?.dataset.productId || ''
  const key = form => productId(form) ? `product:${productId(form)}`
    : `line:${form.closest('[data-cart-line]')?.dataset.cartLine || new URL(form.action).pathname}`
  const lineId = form => form.closest('[data-cart-line]')?.dataset.cartLine || ''
  const buttons = form => [...form.querySelectorAll('button:not([type="button"]), input[type="submit"]')]
  const currentForm = record => record.form.isConnected ? record.form
    : [...document.querySelectorAll(formsSelector)].filter(form => key(form) === record.key && kind(form) === record.action).at(-1) || record.form
  const savedQuantity = input => Number(confirmed.get(lineId(input.form)) ?? input.defaultValue)

  function restoreButton(button) {
    const state = buttonStates.get(button)
    if (!state) return
    clearTimeout(state.timer)
    if (button.tagName === 'INPUT') button.value = state.value
    else button.innerHTML = state.html
    button.disabled = state.disabled
    button.style.minWidth = state.minWidth
    button.removeAttribute('data-cart-state')
    buttonStates.delete(button)
  }

  function labelButton(button, label, phase) {
    if (!buttonStates.has(button)) buttonStates.set(button, {
      html: button.innerHTML, value: button.value, disabled: button.disabled,
      minWidth: button.style.minWidth, timer: null,
    })
    const state = buttonStates.get(button)
    clearTimeout(state.timer)
    const width = button.getBoundingClientRect().width
    if (width) button.style.minWidth = `${width}px`
    if (button.tagName === 'INPUT') button.value = label
    else button.textContent = label
    button.disabled = true
    button.dataset.cartState = phase
  }

  function showPending(record) {
    if (record.action === 'update') {
      currentForm(record).setAttribute('aria-busy', 'true')
      return
    }
    document.querySelectorAll(formsSelector).forEach(form => {
      if (key(form) !== record.key) return
      form.setAttribute('aria-busy', 'true')
      const label = t(record.action === 'add' ? 'Добавляем…' : 'Удаляем…')
      buttons(form).forEach(button => labelButton(button, label, 'pending'))
    })
  }

  function finishButtons(record, success) {
    document.querySelectorAll(formsSelector).forEach(form => {
      if (key(form) !== record.key) return
      form.removeAttribute('aria-busy')
      buttons(form).forEach(button => {
        if (success && record.action === 'add' && kind(form) === 'add') {
          labelButton(button, t('Добавлено'), 'added')
          buttonStates.get(button).timer = setTimeout(() => restoreButton(button), 1500)
        } else restoreButton(button)
      })
    })
  }

  function feedback(form, message, error = false, loginUrl = '', cartLink = true) {
    const host = form.isConnected ? form : document.querySelector('main')
    if (!host) return false
    let region = host.querySelector(':scope > [data-cart-feedback]')
    if (!region) {
      region = document.createElement('p')
      region.dataset.cartFeedback = ''
      host.append(region)
    }
    region.className = `cart-action-feedback${error ? ' cart-action-feedback--error' : ''}`
    region.setAttribute('role', error ? 'alert' : 'status')
    region.setAttribute('aria-live', error ? 'assertive' : 'polite')
    region.setAttribute('aria-atomic', 'true')
    region.replaceChildren(document.createTextNode(message))
    if (!loginUrl && !cartLink) return true
    region.append(document.createTextNode(' '))
    const link = document.createElement('a')
    link.href = loginUrl || '/cart'
    link.textContent = t(loginUrl ? 'Войти' : location.pathname === '/cart' ? 'Обновить корзину' : 'Перейти в корзину')
    region.append(link)
    return true
  }

  function loginPath(value) {
    try {
      const url = new URL(value, location.origin)
      if (url.origin === location.origin && ['/login', '/study/login'].includes(url.pathname))
        return `/login${url.search}`
    } catch { /* Непроверенный URL не становится ссылкой. */ }
    return '/login?next=%2Fcart'
  }

  function validQuantity(input) {
    return input && input.value.trim() !== '' && Number.isInteger(Number(input.value))
      && Number(input.value) >= Number(input.min || 1) && Number(input.value) <= Number(input.max || 99)
  }

  function updateStepper(input) {
    const control = input.closest('[data-quantity-control]')
    if (!control) return
    const value = Number(input.value)
    control.querySelectorAll('[data-quantity-step]').forEach(button => {
      const step = Number(button.dataset.quantityStep)
      const atLimit = Number.isFinite(value) && input.value !== ''
        && (step < 0 ? value <= Number(input.min || 1) : value >= Number(input.max || 99))
      // A native disabled button drops keyboard focus when the last step is taken.
      button.disabled = false
      button.setAttribute('aria-disabled', String(atLimit))
      button.tabIndex = atLimit ? -1 : 0
    })
  }

  function updateProduct(line, item) {
    line.querySelectorAll('[data-cart-product-link]').forEach(link => {
      link.textContent = item.product.name
      link.href = `/products/${encodeURIComponent(item.product.id)}`
    })
    line.querySelectorAll('[data-cart-unit-price]').forEach(node => { node.textContent = money(item.product.price_tiyn) })
    line.querySelectorAll('[data-cart-delete-label]').forEach(node => {
      node.setAttribute('aria-label', t('Удалить {0} из корзины', item.product.name))
    })
  }

  function fillLine(line, item, csrf) {
    line.dataset.cartLine = String(item.id)
    line.dataset.productId = item.product.id
    updateProduct(line, item)
    const input = line.querySelector('input[name="quantity"]')
    if (input) {
      input.id = `cart-quantity-${item.id}`
      input.value = String(item.quantity)
      input.defaultValue = String(item.quantity)
      line.querySelector('label[for]')?.setAttribute('for', input.id)
    }
    line.querySelectorAll('form[data-cart-update]').forEach(form => { form.action = `/cart/items/${item.id}` })
    line.querySelectorAll('form[data-cart-remove]').forEach(form => { form.action = `/cart/items/${item.id}/delete` })
    line.querySelectorAll('input[name="csrf"]').forEach(input => { input.value = csrf })
    return line
  }

  function renderCart(data, record) {
    const content = document.querySelector('[data-cart-content]')
    if (!content) return
    const items = new Map(data.cart.items.map(item => [String(item.id), item]))
    const active = document.activeElement
    let removedFocus = false
    document.querySelectorAll('[data-cart-line]').forEach(line => {
      const item = items.get(line.dataset.cartLine)
      if (!item) {
        removedFocus ||= line.contains(active) || (record.restoreFocus && active === document.body && record.lineId === line.dataset.cartLine)
        confirmed.delete(line.dataset.cartLine)
        editedLines.delete(line.dataset.cartLine)
        line.remove()
      }
    })
    const list = document.querySelector('[data-cart-lines]')
    const template = document.querySelector('template[data-cart-line-template]')
    for (const item of data.cart.items) {
      let line = [...document.querySelectorAll('[data-cart-line]')].find(node => node.dataset.cartLine === String(item.id))
      if (!line && list && template) {
        line = template.content.firstElementChild.cloneNode(true)
        fillLine(line, item, data.csrf)
        list.append(line)
      }
      if (!line) continue
      updateProduct(line, item)
      line.querySelector('[data-cart-subtotal]')?.replaceChildren(document.createTextNode(money(item.subtotal_tiyn)))
      const input = line.querySelector('input[name="quantity"]')
      if (input) {
        // A response for an earlier click must not overwrite the value being edited.
        if (!editedLines.has(line.dataset.cartLine) && input.value !== String(item.quantity))
          input.value = String(item.quantity)
        if (record.action === 'update' && record.lineId === String(item.id)
            && validQuantity(input) && Number(input.value) === item.quantity)
          editedLines.delete(line.dataset.cartLine)
        input.defaultValue = String(item.quantity)
        confirmed.set(String(item.id), String(item.quantity))
        updateStepper(input)
      }
    }
    document.querySelectorAll('[data-cart-total]').forEach(node => { node.textContent = money(data.cart.total_tiyn) })
    const empty = document.querySelector('[data-cart-empty]')
    content.hidden = data.cart.items.length === 0
    if (empty) empty.hidden = data.cart.items.length !== 0
    if (removedFocus) {
      const target = data.cart.items.length ? content.querySelector('input[name="quantity"], a, button')
        : empty?.querySelector('h2, a')
      if (target && target.tagName === 'H2') target.tabIndex = -1
      target?.focus({ preventScroll: true })
    }
    refresh()
  }

  function validResult(data) {
    return data?.ok === true && Number.isSafeInteger(data.cartCount) && data.cartCount >= 0
      && typeof data.csrf === 'string' && Array.isArray(data.cart?.items)
      && Number.isSafeInteger(data.cart.total_tiyn) && data.cart.total_tiyn >= 0
      && data.cart.items.every(item => Number.isSafeInteger(item.id) && item.id > 0
        && Number.isSafeInteger(item.quantity) && item.quantity > 0 && item.quantity <= 99
        && Number.isSafeInteger(item.subtotal_tiyn) && item.subtotal_tiyn >= 0
        && typeof item.product?.id === 'string' && typeof item.product.name === 'string'
        && Number.isSafeInteger(item.product.price_tiyn) && item.product.price_tiyn > 0)
  }

  async function execute(record) {
    if (destroyed) return
    record.started = true
    const controller = new AbortController()
    record.controller = controller
    const timeout = setTimeout(() => controller.abort(), 25000)
    let success = false
    try {
      const csrf = getCommerce()?.csrf
      if (csrf) record.params.set('csrf', csrf)
      const response = await fetch(record.url, {
        method: 'POST', credentials: 'same-origin', redirect: 'error', signal: controller.signal,
        headers: { Accept: 'application/json', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' },
        body: record.params,
      })
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('uncertain')
      const data = await response.json()
      if (destroyed) return
      if (!response.ok) {
        failures++
        feedback(currentForm(record), response.status === 401 ? t('Чтобы продолжить, войдите в аккаунт.')
          : t(typeof data.detail === 'string' ? data.detail : 'Не удалось изменить корзину. Попробуйте ещё раз.'),
        true, response.status === 401 ? loginPath(data.loginUrl) : '')
        return
      }
      if (!validResult(data)) throw new Error('uncertain')
      success = true
      try { onCartChanged(data, { action: record.action, productId: record.productId, form: record.form }) }
      catch { /* Серверное действие уже выполнено: сбой подписи не вызывает повтор POST. */ }
      renderCart(data, record)
      uncertain = false
      document.querySelector('[data-cart-checkout-error]')?.remove()
      if (record.action === 'add')
        feedback(currentForm(record), t('Товар добавлен в корзину'))
    } catch {
      failures++
      uncertain = true
      if (!destroyed) feedback(currentForm(record), t(success
        ? 'Не удалось обновить вид корзины. Обновите страницу.'
        : 'Не удалось получить ответ. Проверьте корзину перед повторным действием.'), true)
    } finally {
      clearTimeout(timeout)
      pending.delete(record.key)
      if (!destroyed) finishButtons(record, success)
      // Это новое указанное пользователем количество, а не повтор неопределённого запроса.
      if (success && !uncertain && record.queued && !destroyed) submit(record.queued)
    }
  }

  function submit(form) {
    const action = kind(form)
    const id = key(form)
    // Changing the interface language replaces forms while requests can still be queued.
    if (!form.isConnected) {
      form = currentForm({ form, action, key: id })
      if (!form.isConnected) return
    }
    if (action === 'remove') {
      for (const draft of [...timers.keys()]) if (key(draft) === id) {
        clearTimeout(timers.get(draft)); timers.delete(draft)
      }
    }
    const input = form.elements.namedItem('quantity')
    if (input && !validQuantity(input)) {
      feedback(form, t('Укажите количество от 1 до 99.'), true, '', false)
      return
    }
    const url = new URL(form.action, location.origin)
    if (url.origin !== location.origin || !/^\/(?:study\/)?cart\/items(?:\/\d+(?:\/delete)?)?\/?$/.test(url.pathname)) return
    const existing = pending.get(id)
    if (existing) {
      if (action === 'remove' && existing.action === 'update') existing.queued = form
      if (action === 'update' && existing.action === 'update' && !existing.queued?.matches('[data-cart-remove]')) {
        if (!existing.started) {
          existing.params.set('quantity', String(Number(input.value)))
        } else existing.queued = Number(input.value) === Number(existing.params.get('quantity')) ? null : form
      }
      return
    }
    form.querySelector(':scope > [data-cart-feedback]')?.remove()
    if (action === 'update' && Number(input.value) === savedQuantity(input) && !uncertain) {
      editedLines.delete(lineId(form))
      return
    }
    const params = new URLSearchParams()
    for (const [name, value] of new FormData(form)) if (typeof value === 'string') params.append(name, value)
    if (input) params.set('quantity', String(Number(input.value)))
    const record = { key: id, action, productId: productId(form), lineId: lineId(form), form,
      params, url: url.href, started: false, queued: null,
      restoreFocus: action === 'remove' && form.contains(document.activeElement) }
    pending.set(id, record)
    showPending(record)
    // Последовательная отправка не позволяет запоздалому ответу вернуть старую сумму корзины.
    sequence = sequence.catch(() => {}).then(() => execute(record))
  }

  function schedule(form, delay = 250) {
    clearTimeout(timers.get(form))
    timers.set(form, setTimeout(() => { timers.delete(form); submit(form) }, delay))
  }

  // The last keystroke may still be debounced when checkout is clicked.
  // Flush all rows and wait for any newer input made while the server was replying.
  async function openCheckout(control, url) {
    if (openingCheckout) return
    openingCheckout = true
    const initialFailures = failures
    try {
      while (!destroyed && control.isConnected) {
        if (uncertain) {
          feedback(control.parentElement, t('Не удалось получить ответ. Проверьте корзину перед повторным действием.'), true)
          control.parentElement.querySelector(':scope > [data-cart-feedback]').dataset.cartCheckoutError = ''
          return
        }
        for (const form of document.querySelectorAll('form[data-cart-update]')) {
          const input = form.elements.namedItem('quantity')
          clearTimeout(timers.get(form))
          timers.delete(form)
          const record = pending.get(key(form))
          if (record?.action === 'remove' || record?.queued?.matches('[data-cart-remove]')) continue
          if (!validQuantity(input)) {
            feedback(form, t('Укажите количество от 1 до 99.'), true, '', false)
            input.focus()
            return
          }
          if (record || Number(input.value) !== savedQuantity(input)) submit(form)
        }
        if (!pending.size) {
          if (!document.querySelector('[data-cart-content]')?.hidden) location.assign(url)
          return
        }
        await sequence
        if (failures !== initialFailures) return
      }
    } finally {
      openingCheckout = false
    }
  }

  function onSubmit(event) {
    const form = event.target
    if (!(form instanceof HTMLFormElement) || event.defaultPrevented) return
    if (form.matches(formsSelector)) {
      event.preventDefault()
      clearTimeout(timers.get(form))
      timers.delete(form)
      submit(form)
    } else if (form.method === 'get' && new URL(form.action).pathname === '/checkout') {
      event.preventDefault()
      openCheckout(form, form.action)
    }
  }

  function onClick(event) {
    const checkout = event.target.closest?.('a[data-cart-checkout], [data-cart-content] a[href="/checkout"]')
    if (checkout && !event.defaultPrevented && event.button === 0
        && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      event.preventDefault()
      openCheckout(checkout, checkout.href)
      return
    }
    const button = event.target.closest?.('[data-quantity-step]')
    if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true') return
    const input = button.closest('[data-quantity-control]')?.querySelector('input[name="quantity"]')
    if (!input) return
    event.preventDefault()
    const min = Number(input.min || 1), max = Number(input.max || 99)
    const current = input.value.trim() === '' ? NaN : Number(input.value)
    input.value = String(Math.min(max, Math.max(min, Number.isFinite(current)
      ? Math.trunc(current) + Number(button.dataset.quantityStep) : min)))
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }

  function onChange(event) {
    const input = event.target
    if (!input.matches?.(quantitySelector)) return
    updateStepper(input)
    if (input.form?.matches('form[data-cart-update]')) schedule(input.form, 0)
  }

  function onInput(event) {
    const input = event.target
    if (!input.matches?.(quantitySelector)) return
    updateStepper(input)
    if (!input.form?.matches('form[data-cart-update]')) return
    editedLines.add(lineId(input.form))
    input.form.querySelector(':scope > [data-cart-feedback]')?.remove()
    if (validQuantity(input)) schedule(input.form)
    else {
      clearTimeout(timers.get(input.form)); timers.delete(input.form)
      const earlier = pending.get(key(input.form))
      if (earlier?.queued?.matches('[data-cart-update]')) earlier.queued = null
    }
  }

  function onKeydown(event) {
    const input = event.target
    if (event.key === 'Enter' && input.matches?.(quantitySelector) && input.form?.matches('form[data-cart-update]')) {
      event.preventDefault()
      schedule(input.form, 0)
    }
  }

  function refresh() {
    if (destroyed) return
    document.querySelectorAll(quantitySelector).forEach(input => {
      updateStepper(input)
      const id = input.closest('[data-cart-line]')?.dataset.cartLine
      if (id && !confirmed.has(id)) confirmed.set(id, input.defaultValue)
    })
    document.querySelectorAll('[data-cart-fallback]').forEach(button => { button.hidden = true })
    const csrf = getCommerce()?.csrf
    if (csrf) document.querySelectorAll(`${formsSelector.split(', ').map(s => `${s} input[name="csrf"]`).join(', ')}`)
      .forEach(input => { input.value = csrf })
    pending.forEach(showPending)
  }

  document.addEventListener('submit', onSubmit)
  document.addEventListener('click', onClick)
  document.addEventListener('change', onChange)
  document.addEventListener('input', onInput)
  document.addEventListener('keydown', onKeydown)
  const observer = new MutationObserver(records => {
    if (records.some(record => [...record.addedNodes].some(node => node.nodeType === 1
      && (node.matches?.(`${formsSelector}, [data-quantity-control]`) || node.querySelector?.(`${formsSelector}, [data-quantity-control]`))))) refresh()
  })
  observer.observe(document.body, { childList: true, subtree: true })
  refresh()
  return {
    refresh,
    reconcile(data) {
      if (destroyed || !validResult(data)) return false
      renderCart(data, {})
      return true
    },
    destroy() {
      destroyed = true
      observer.disconnect()
      document.removeEventListener('submit', onSubmit)
      document.removeEventListener('click', onClick)
      document.removeEventListener('change', onChange)
      document.removeEventListener('input', onInput)
      document.removeEventListener('keydown', onKeydown)
      timers.forEach(clearTimeout)
      timers.clear()
      pending.forEach(record => record.controller?.abort())
      pending.clear()
      for (const button of [...buttonStates.keys()]) restoreButton(button)
    },
  }
}
