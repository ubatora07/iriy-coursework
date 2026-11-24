// Адрес, имя, телефон и комментарий остаются в sessionStorage этой вкладки.
// У этих полей нет name: браузер не включает их в POST даже при выключенном JS.
import { t } from './i18n.js'

const prefix = 'iriy.checkout.v1.'
const fields = ['city', 'pickup', 'name', 'phone', 'comment']
const field = (form, key) => form.querySelector('#checkout-' + key)
const storeKey = (owner, suffix) => prefix + owner + '.' + suffix
const pickupGroups = new WeakMap()

function read(key) {
  try { return JSON.parse(sessionStorage.getItem(key)) } catch { return null }
}
function write(key, value) {
  try {
    if (value === null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, JSON.stringify(value))
  } catch { /* Заказ доступен и при отключённом хранилище. */ }
}

function refreshAddress(form) {
  const panel = form.querySelector('[data-checkout-address]')
  if (!panel) return
  const option = field(form, 'pickup').selectedOptions[0]
  panel.hidden = !option?.value
  panel.querySelector('span').textContent = option?.value
    ? option.parentElement.label + ' · ' + option.dataset.address : ''
}

function filterPickups(form) {
  const pickup = field(form, 'pickup'), city = field(form, 'city')
  if (!pickup || !city) return
  if (!pickupGroups.has(pickup)) pickupGroups.set(pickup, [...pickup.querySelectorAll('optgroup')])
  const group = pickupGroups.get(pickup).find(group => group.querySelector('option')?.dataset.city === city.value)
  const selected = pickup.value
  pickup.replaceChildren(pickup.options[0], ...(group ? [group] : []))
  pickup.value = selected
  if (!pickup.value) pickup.selectedIndex = 0
  form.querySelector('[data-checkout-city-field]').hidden = false
}

export function setCheckoutCity(city) {
  const form = document.querySelector('[data-checkout-form]')
  const input = form && field(form, 'city')
  if (!input || input.value === city || !Array.from(input.options).some(option => option.value === city)) return
  input.value = city
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

function captureDraft(form) {
  const draft = {payment: form.querySelector('[name="pickup_payment"]:checked')?.value}
  for (const key of fields) draft[key] = field(form, key)?.value || ''
  return draft
}

function refreshReceipt(receipt) {
  const key = suffix => storeKey(receipt.dataset.owner, suffix)
  const orderKey = key('order.' + receipt.dataset.order)
  const match = /^#receipt-([a-f0-9]{64})$/.exec(location.hash)
  if (match) {
    const pending = read(key('pending'))
    if (pending?.revision === match[1]) {
      write(orderKey, pending.details)
      write(key('pending'), null)
      write(key('draft'), null)
    }
    history.replaceState(history.state, '', location.pathname + location.search)
  }
  const stamp = receipt.querySelector('time')
  stamp.textContent = new Intl.DateTimeFormat(document.documentElement.lang, {
    dateStyle: 'long', timeStyle: 'short', timeZone: 'Asia/Almaty'
  }).format(new Date(stamp.dateTime))
  const details = read(orderKey)
  const panel = receipt.querySelector('[data-receipt-local]')
  panel.hidden = !details
  if (!details) return
  for (const key of ['place', 'name', 'phone', 'comment'])
    panel.querySelector('[data-receipt-' + key + ']').textContent = details[key]
  panel.querySelector('[data-receipt-address]').textContent = t(details.city) + ' · ' + details.address
  const payment = { card: 'Картой', cash: 'Наличными' }[details.payment]
  panel.querySelector('[data-receipt-payment-field]').hidden = !payment
  if (payment) panel.querySelector('[data-receipt-payment]').textContent = t(payment)
  panel.querySelector('[data-receipt-note]').hidden = !details.comment
}

export function refreshCheckout() {
  const form = document.querySelector('[data-checkout-form]')
  if (form) {
    const draft = read(storeKey(form.dataset.owner, 'draft'))
    const city = field(form, 'city')
    if (city && draft?.city && Array.from(city.options).some(option => option.value === draft.city)) city.value = draft.city
    filterPickups(form)
    if (draft) {
      for (const key of ['pickup', 'name', 'phone', 'comment']) {
        const input = field(form, key)
        if (input && typeof draft[key] === 'string') input.value = draft[key]
      }
      if (['card', 'cash'].includes(draft.payment)) field(form, draft.payment).checked = true
    }
    refreshAddress(form)
  }
  const receipt = document.querySelector('[data-checkout-receipt]')
  if (receipt) refreshReceipt(receipt)
}

function edit(event) {
  const form = event.target.closest('[data-checkout-form]')
  if (!form) return
  if (event.target.id === 'checkout-city') filterPickups(form)
  write(storeKey(form.dataset.owner, 'draft'), captureDraft(form))
  if (['checkout-city', 'checkout-pickup'].includes(event.target.id)) refreshAddress(form)
}
document.addEventListener('input', edit)
document.addEventListener('change', edit)
document.addEventListener('submit', event => {
  const form = event.target
  if (form.matches('form[action="/logout"]')) {
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith(prefix)) sessionStorage.removeItem(key)
      }
    } catch { /* Хранилище недоступно. */ }
  }
  if (!form.matches('[data-checkout-form]') || event.defaultPrevented) return
  const option = field(form, 'pickup')?.selectedOptions[0]
  if (!option?.value) return
  const {name, phone, comment, payment} = captureDraft(form)
  write(storeKey(form.dataset.owner, 'pending'), {
    revision: form.elements.cart_revision.value,
    details: { name: name.trim(), phone: phone.trim(), comment: comment.trim(), payment,
      place: option.dataset.place, city: option.dataset.city, address: option.dataset.address }
  })
})
window.addEventListener('pageshow', event => {
  if (event.persisted && document.querySelector('[data-checkout-form], [data-checkout-receipt]')) location.reload()
})
