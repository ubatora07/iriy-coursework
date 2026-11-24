/*
 * Справочный поиск по симптомам. Тема содержит шаблоны фраз и реальные ID
 * каталога. Это поиск по подготовленному списку, а не медицинский диагноз.
 * Регулярные выражения узнают разные формы слов на трёх языках.
 */
const topics = [
  {
    label: 'Насморк и уход за носом',
    pattern:
      'насм(?:о(?:р\\p{L}*)?)?|сопл\\p{L}*|ринит\\p{L}*|заложенн\\p{L}*(?: нос\\p{L}*)?|заложен\\p{L}* нос\\p{L}*|нос\\p{L}* заложен\\p{L}*|не дышит нос|течет (?:из )?нос\\p{L}*|runny nose|blocked nose|stuffy nose|nasal congestion|rhinitis|мұрыннан су ағу|мұрын(?:ның)? бітел\\p{L}*|мұрным бітел\\p{L}*',
    ids: ['europharma-2459', 'europharma-2470', 'europharma-329'],
  },
  {
    label: 'Головная боль',
    pattern:
      'головн\\p{L}* бол\\p{L}*|болит голова|голова болит|бол\\p{L}* в голове|headache|head hurts|басым ауырады|бас ауыруы|бас ауруы',
    ids: ['europharma-4126', 'europharma-10204'],
  },
  {
    label: 'Температура',
    pattern:
      'температур\\p{L}*|жаропонижающ\\p{L}*|fever|high temperature|temperature|дене қызуы|қызу',
    ids: ['europharma-4126', 'europharma-10204'],
  },
  {
    label: 'Аллергия',
    pattern: 'аллер\\p{L}*|поллиноз\\p{L}*|антигистамин\\p{L}*|allergy|allergies|antihistamine',
    ids: ['europharma-5210'],
  },
  {
    label: 'Горло',
    pattern:
      'болит горло|горло болит|бол\\p{L}* в горле|першит(?: в горле)?|першени\\p{L}*|горло|sore throat|throat pain|тамағым ауырады|тамақ(?:тың)? ауыруы|тамақ ауруы',
    ids: ['europharma-7990'],
  },
  {
    label: 'Кашель',
    pattern: 'кашель|кашл\\p{L}*|муколитик\\p{L}*|cough|coughing|жөтел\\p{L}*',
    ids: ['europharma-2331'],
  },
  {
    label: 'Простуда',
    pattern: 'простуд\\p{L}*|common cold|cold|суық тию',
    ids: [
      'europharma-2459',
      'europharma-2470',
      'europharma-329',
      'europharma-4126',
      'europharma-10204',
      'europharma-7990',
    ],
  },
]
// Служебные слова не описывают товар. Set позволяет быстро исключить их
// из оставшихся слов запроса: например, «у меня» в «у меня насморк».
const filler = new Set(
  'у меня мне нам нас я мы есть от для при средство средства лекарство лекарства препарат препараты что можно поможет нужно найти пожалуйста и или i have a my am please find for medicine remedy with the and or мен менде маған дәрі дәрілер үшін'.split(
    ' ',
  ),
)
// Возвращает подписи найденных тем, набор ID и оставшиеся слова запроса.
// Эти оставшиеся слова тоже проверяются: «насморк магний» не игнорирует магний.
export function keywordIntent(query) {
  const normalized = query
    .toLocaleLowerCase('ru')
    .replace(/ё/g, 'е')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
  const labels = [],
    productIds = new Set(),
    consumed = []
  for (const topic of topics) {
    const pattern = new RegExp(`(?:^|\\s)(?:${topic.pattern})(?=\\s|$)`, 'gu')
    let found = false
    for (const match of normalized.matchAll(pattern)) {
      // Отрицание важно: «нет насморка» и «без температуры» не означают жалобу.
      if (/(?:^|\s)(?:нет|без|не|no|without|not)$/.test(normalized.slice(0, match.index).trimEnd()))
        continue
      consumed.push([match.index, match.index + match[0].length])
      found = true
    }
    if (found) {
      labels.push(topic.label)
      topic.ids.forEach((id) => productIds.add(id))
    }
  }
  if (!labels.length) return null
  // Убираем только части, распознанные как симптомы. Название бренда или
  // вещества остаётся дополнительным условием фильтрации каталога.
  const rest = normalized
    .split('')
    .map((char, index) =>
      consumed.some(([start, end]) => index >= start && index < end) ? ' ' : char,
    )
    .join('')
  return {
    labels,
    productIds,
    remaining: rest.split(/\s+/).filter((token) => token && !filler.has(token)),
  }
}
