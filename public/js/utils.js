/*
 * Небольшие помощники для HTML: иконки, фото упаковки и запасная иллюстрация.
 * Готовые SVG лежат в icons.js и medicine-art.js. Это ресурсы, не фреймворк.
 * Любые значения, вставляемые в текст/атрибуты HTML, проходят escapeHtml.
 */
import { icons } from './icons.js'
import { MedicineArt } from './medicine-art.js'
import { t } from './i18n.js'
import { escapeHtml as h } from './html.js'
export { escapeHtml, h } from './html.js'

// Берём готовый SVG по имени, меняем размер и только переданные атрибуты.
// attrs задаётся кодом приложения, а не пользовательским HTML.
export function icon(name, size = 20, attrs = '') {
  let svg = icons[name] || icons.Cross
  const custom =
    typeof attrs === 'object'
      ? Object.entries(attrs)
          .map(
            ([key, value]) =>
              `${key === 'strokeWidth' ? 'stroke-width' : key === 'className' ? 'class' : key}="${h(value)}"`,
          )
          .join(' ')
      : attrs
  for (const match of custom.matchAll(/([\w-]+)="[^"]*"/g))
    svg = svg.replace(new RegExp(` ${match[1]}="[^"]*"`), '')
  return svg
    .replace('width="24"', `width="${size}"`)
    .replace('height="24"', `height="${size}"`)
    .replace('<svg ', `<svg ${custom} `)
}
// По ID запоминаем товар для обработки ошибки загрузки его фотографии.
const imageItems = new Map()
// Фото разрешено только с сервера Europharma и приходит через наш API.
// Если ссылки нет, сразу используем явно обозначенную иллюстрацию.
export function medicineImage(medicine, className = '', hero = false) {
  imageItems.set(medicine.id, medicine)
  let source = ''
  try {
    const url = new URL(medicine.imageUrl)
    if (
      url.protocol === 'https:' &&
      url.hostname === 'st.europharma.kz' &&
      !url.username &&
      !url.password &&
      !url.port
    )
      source = `/api/image?url=${encodeURIComponent(url.href)}`
  } catch {
    /* В каталоге может не быть фотографии. */
  }
  if (!source) return fallback(medicine, className, hero)
  return `<img class="medicine-photo ${h(className)}" src="${h(source)}" alt="${h(t('{0}: упаковка', medicine.name))}" width="260" height="200" loading="lazy" decoding="async" data-medicine-image="${h(medicine.id)}" data-hero="${hero}" style="display:block;object-fit:contain;width:100%;height:100%">`
}
function fallback(medicine, className = '', hero = false) {
  return `<span class="medicine-photo-fallback ${h(className)}" role="img" aria-label="${h(t('{0}: иллюстрация упаковки', medicine.name))}" style="display:grid;place-items:center;width:100%;height:100%">${MedicineArt({ medicine, hero })}</span>`
}
// error изображения не всплывает, поэтому слушаем его в фазе capture (true).
// Недоступное фото заменяем иллюстрацией, не меняя структуру всей карточки.
document.addEventListener(
  'error',
  (event) => {
    const image = event.target
    if (!(image instanceof HTMLImageElement) || !image.dataset.medicineImage) return
    const medicine = imageItems.get(image.dataset.medicineImage)
    if (medicine)
      image.outerHTML = fallback(
        medicine,
        image.className.replace('medicine-photo', '').trim(),
        image.dataset.hero === 'true',
      )
  },
  true,
)
