/* Общий блок заказа в карточке средства. Цены относятся только к учебным товарам. */
import { escapeHtml as h, icon } from './utils.js'
import { t } from './i18n.js'

const tr = (key, ...values) => h(t(key, ...values))
const money = value => `${Math.floor(value / 100).toLocaleString('ru-RU')},${String(value % 100).padStart(2, '0')} ₸`

export function purchasePanel(medicine, context) {
  const product = context?.products?.[medicine.id]
  if (!product || !/^training-[a-zA-Z0-9-]+$/.test(product.id)
      || !Number.isSafeInteger(product.price_tiyn) || product.price_tiyn <= 0) {
    return `<section class="medicine-purchase-panel purchase-unavailable"><div><strong>${tr('Учебный заказ')}</strong><p>${tr('Для этого средства учебный заказ не предусмотрен')}</p></div><a id="medicine-order-action" class="secondary-button" href="/catalog">${tr('Выбрать товар для заказа')}${icon('ArrowUpRight', 17)}</a></section>`
  }
  const productPath = `/products/${encodeURIComponent(product.id)}`
  const action = context.userRole && context.csrf
    ? `<form action="/cart/items" method="post" data-cart-add><input type="hidden" name="csrf" value="${h(context.csrf)}"><input type="hidden" name="product_id" value="${h(product.id)}"><input type="hidden" name="quantity" value="1"><button id="medicine-order-action" type="submit" class="primary-button">${icon('ShoppingCart', 18)}${tr('В корзину')}</button></form>`
    : `<a id="medicine-order-action" class="primary-button" href="/login?next=${encodeURIComponent(productPath)}">${icon('ShoppingCart', 18)}${tr('Войти и добавить')}</a>`
  return `<section class="medicine-purchase-panel" aria-label="${tr('Учебный заказ')}"><div><span class="purchase-label">${tr('Условная цена')}</span><strong class="purchase-price">${h(money(product.price_tiyn))}</strong>${product.name !== medicine.name ? `<a class="purchase-name" href="${h(productPath)}">${h(product.name)}</a>` : ''}<p>${tr('Цена и наличие в реальной аптеке уточняются отдельно.')}</p></div>${action}</section>`
}
