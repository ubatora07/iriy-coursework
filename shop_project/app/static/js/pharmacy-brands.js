/*
 * Соответствие точного названия аптечной сети её локальному логотипу.
 * Не назначаем известный бренд похожему или неизвестному названию:
 * для него интерфейс покажет аккуратную букву вместо выдуманного логотипа.
 */
const brands = {
  europharma: {
    name: 'Europharma',
    logo: '/pharmacy-logos/europharma.png',
    source: 'https://europharma.kz/',
  },
  biosfera: {
    name: 'Биосфера',
    logo: '/pharmacy-logos/biosfera.svg',
    source: 'https://biosfera.kz/',
  },
  rauza: { name: 'Рауза-АДЕ', logo: '/pharmacy-logos/rauza.png', source: 'https://rauza-ade.kz/' },
  sadykhan: {
    name: 'Садыхан',
    logo: '/pharmacy-logos/sadykhan.png',
    source: 'https://sadykhan.kz/',
  },
  gippokrat: {
    name: 'Гиппократ',
    logo: '/pharmacy-logos/gippokrat.png',
    source: 'https://gippokrat.kz/',
  },
}

// Убираем кавычки, слово «аптека» по краям и различия регистра.
// Затем сравниваем полное имя с разрешёнными вариантами.
export function pharmacyBrand(name) {
  const plain = name
    .normalize('NFKC')
    .toLocaleLowerCase('ru')
    .replace(/[«»"“”]/g, '')
    .trim()
    .replace(/^аптека\s+/u, '')
    .replace(/\s+аптека$/u, '')
    .trim()
  if (/^(europharma|еврофарма)$/u.test(plain)) return brands.europharma
  if (/^(биосфера|biosfera)$/u.test(plain)) return brands.biosfera
  if (/^рауза[\s-]*аде$/u.test(plain)) return brands.rauza
  if (/^(садыхан|sadykhan)$/u.test(plain)) return brands.sadykhan
  if (/^(гиппократ|gippokrat)$/u.test(plain)) return brands.gippokrat
}
