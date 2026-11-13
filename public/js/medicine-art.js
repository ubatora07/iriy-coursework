/*
 * Готовые SVG-иллюстрации упаковок для случая, когда реальное фото отсутствует.
 * Это условный рисунок, а не фотография конкретного лекарства. Геометрию SVG
 * не меняем; MedicineArt выбирает форму/цвет и безопасно подставляет название.
 * Уникальные ID нужны, чтобы градиенты разных карточек не ссылались друг на друга.
 */
import { escapeHtml as h } from './html.js';
let nextId = 0;
const colors = {
    mint: { ink: '#176e6e', mid: '#82d6ce', light: '#dff6f4', dark: '#22a99b' },
    blue: { ink: '#2857ae', mid: '#91c5fb', light: '#e2f1ff', dark: '#4279de' },
    peach: { ink: '#a55b43', mid: '#f0b196', light: '#fff0e6', dark: '#df886b' },
    violet: { ink: '#6151a3', mid: '#bcb2ef', light: '#eeeaff', dark: '#8b76d7' },
    yellow: { ink: '#927332', mid: '#edcf79', light: '#fff6d9', dark: '#c8a240' },
    rose: { ink: '#a84d72', mid: '#e9a8c1', light: '#fde6ee', dark: '#ce799c' },
};
function nameLines(name, length = 15) {
    const words = name.trim().split(/\s+/);
    const lines = [''];
    for (const word of words) {
        const last = lines.length - 1;
        if (lines[last] && `${lines[last]} ${word}`.length > length && lines.length < 2) {
            lines.push(word);
        }
        else {
            lines[last] += `${lines[last] ? ' ' : ''}${word}`;
        }
    }
    return lines.map(line => line.length > 22 ? `${line.slice(0, 21)}…` : line);
}
function short(value, length) {
    return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}
// Готовые векторные иллюстрации упаковок: внешняя фотография им не нужна.
export function MedicineArt({ medicine, hero = false }) {
    const id = `medicine-${++nextId}`;
    const tone = colors[medicine.tone];
    const lines = nameLines(medicine.name);
    const nameSize = Math.max(...lines.map(line => line.length)) > 16 ? 15 : 18;
    return `<svg class="${h(`medicine-art${hero ? ' medicine-art--hero' : ''}`)}" viewBox="0 0 260 200" fill="none" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id="${h(`${id}-paper`)}" x1="57" y1="36" x2="209" y2="173" gradientUnits="userSpaceOnUse">
          <stop stop-color="#fff"></stop>
          <stop offset=".73" stop-color="#fbfdff"></stop>
          <stop offset="1" stop-color="#eaf0f9"></stop>
        </linearGradient>
        <linearGradient id="${h(`${id}-side`)}" x1="197" y1="92" x2="220" y2="92" gradientUnits="userSpaceOnUse">
          <stop stop-color="#d4e0ed"></stop>
          <stop offset="1" stop-color="#f4f8fd"></stop>
        </linearGradient>
        <linearGradient id="${h(`${id}-band`)}" x1="90" y1="118" x2="172" y2="173" gradientUnits="userSpaceOnUse">
          <stop stop-color="${h(tone.light)}"></stop>
          <stop offset=".55" stop-color="${h(tone.mid)}"></stop>
          <stop offset="1" stop-color="${h(tone.light)}"></stop>
        </linearGradient>
        <linearGradient id="${h(`${id}-bottle`)}" x1="84" y1="104" x2="177" y2="104" gradientUnits="userSpaceOnUse">
          <stop stop-color="#734021"></stop>
          <stop offset=".13" stop-color="#a86c37"></stop>
          <stop offset=".42" stop-color="#b17d44"></stop>
          <stop offset=".77" stop-color="#8d552b"></stop>
          <stop offset="1" stop-color="#5e371f"></stop>
        </linearGradient>
        <linearGradient id="${h(`${id}-plastic`)}" x1="85" y1="70" x2="179" y2="85" gradientUnits="userSpaceOnUse">
          <stop stop-color="#dbe5ef"></stop>
          <stop offset=".24" stop-color="#fff"></stop>
          <stop offset=".7" stop-color="#fcfdff"></stop>
          <stop offset="1" stop-color="#d6e3ee"></stop>
        </linearGradient>
        <linearGradient id="${h(`${id}-label`)}" x1="86" y1="110" x2="176" y2="110" gradientUnits="userSpaceOnUse">
          <stop stop-color="#e9edf1"></stop>
          <stop offset=".18" stop-color="#fff"></stop>
          <stop offset=".76" stop-color="#fcfdff"></stop>
          <stop offset="1" stop-color="#dae3ed"></stop>
        </linearGradient>
        <radialGradient id="${h(`${id}-shadow`)}">
          <stop stop-color="#264e7c" stop-opacity=".2"></stop>
          <stop offset="1" stop-color="#264e7c" stop-opacity="0"></stop>
        </radialGradient>
        <clipPath id="${h(`${id}-box-band`)}"><path d="M54 127H197V166H54Z"></path></clipPath>
      </defs>

      <ellipse cx="133" cy="178" rx="${h(medicine.pack === 'box' ? 105 : 73)}" ry="11" fill="${h(`url(#${id}-shadow)`)}"></ellipse>

      ${medicine.pack === 'box' ? `<g transform="rotate(-4 130 105)">
          <path d="M54 45L76 30H219L197 45H54Z" fill="#fcfeff" stroke="#dde7f0" stroke-width=".7"></path>
          <path d="M197 45L219 30V151L197 166V45Z" fill="${h(`url(#${id}-side)`)}" stroke="#dce2d9" stroke-width=".7"></path>
          <path d="M54 45H197V166H54V45Z" fill="${h(`url(#${id}-paper)`)}" stroke="#e2e5df" stroke-width=".8"></path>
          <path d="M197 127L219 112V151L197 166V127Z" fill="${h(tone.mid)}"></path>
          <path d="M54 127H197V166H54V127Z" fill="${h(`url(#${id}-band)`)}"></path>
          <g clip-path="${h(`url(#${id}-box-band)`)}">
            <path d="M134 180C133 150 151 127 183 120C211 114 216 101 221 88" stroke="${h(tone.mid)}" stroke-width="18"></path>
            <path d="M157 185C155 153 169 140 190 135C215 128 230 112 232 93" stroke="${h(tone.dark)}" stroke-width="1.2" opacity=".65"></path>
            <path d="M167 187C165 156 180 144 201 139C225 132 237 115 240 98" stroke="${h(tone.dark)}" stroke-width="1.2" opacity=".4"></path>
          </g>
          <text x="65" y="61" fill="${h(tone.ink)}" font-size="6.2" font-weight="600" letter-spacing="1.1" font-family="Arial, sans-serif">${h(short(medicine.manufacturer, 26).toUpperCase())}</text>
          <path d="M65 68H81" stroke="${h(tone.mid)}" stroke-width="2"></path>
          <text fill="${h(tone.ink)}" font-size="${h(nameSize)}" font-weight="700" letter-spacing="-.4" font-family="Arial, sans-serif">
            ${(lines.map((line, index) => `<tspan x="65" y="${h(89 + index * 20)}">${h(line)}</tspan>`)).join('')}
          </text>
          <text x="65" y="${h(lines.length === 2 ? 120 : 107)}" fill="#6f756e" font-size="6.6" font-family="Arial, sans-serif">${h(short(medicine.subtitle, 32))}</text>
          <text x="65" y="144" fill="${h(tone.ink)}" font-size="7" font-weight="600" font-family="Arial, sans-serif">${h(short(medicine.ingredient, 22))}</text>
          <text x="65" y="155" fill="${h(tone.ink)}" opacity=".7" font-size="5.7" font-family="Arial, sans-serif">${h(short(medicine.subtitle, 26))}</text>
          <path d="M204 49V102M208 47V99M212 44V96" stroke="${h(tone.ink)}" stroke-width=".6" opacity=".18"></path>
          <path d="M57 47H195" stroke="#fff" stroke-width="1.5"></path>
          <path d="M56 48H67L91 165H76L56 48Z" fill="white" opacity=".2"></path>
        </g>` : ''}

      ${medicine.pack === 'bottle' ? `<g transform="rotate(5 131 107)">
          <path d="M104 47H157V59C157 65 177 67 177 83V161C177 170 170 175 131 175C92 175 84 170 84 161V83C84 67 104 65 104 59V47Z" fill="${h(`url(#${id}-${medicine.category === 'care' ? 'plastic' : 'bottle'})`)}"></path>
          <path d="M94 79C94 72 105 72 109 65" stroke="#f1d4a7" stroke-opacity=".28" stroke-width="4" stroke-linecap="round"></path>
          <path d="M93 86V162" stroke="#fff" stroke-opacity=".12" stroke-width="3" stroke-linecap="round"></path>
          <rect x="94" y="31" width="73" height="29" rx="5" fill="${h(`url(#${id}-plastic)`)}" stroke="#dce2dd" stroke-width=".7"></rect>
          ${(Array.from({ length: 14 }, (_, index) => `<path d="${h(`M${99 + index * 4.6} 35V55`)}" stroke="#acb9af" stroke-width=".65" opacity=".43"></path>`)).join('')}
          <path d="M96 59H164" stroke="#5a351f" stroke-width="2" opacity=".55"></path>
          <path d="M85 91C112 93 150 93 176 91V158C149 161 112 161 85 158V91Z" fill="${h(`url(#${id}-label)`)}"></path>
          <path d="M85 141C112 144 150 144 176 141V158C149 161 112 161 85 158V141Z" fill="${h(`url(#${id}-band)`)}"></path>
          <text x="131" y="104" text-anchor="middle" fill="${h(tone.ink)}" font-size="5.5" letter-spacing="1.1" font-family="Arial, sans-serif">${h(short(medicine.manufacturer, 19).toUpperCase())}</text>
          <text text-anchor="middle" fill="${h(tone.ink)}" font-size="${h(lines.some(line => line.length > 11) ? 11 : 14)}" font-weight="700" letter-spacing="-.3" font-family="Arial, sans-serif">
            ${(nameLines(medicine.name, 11).map((line, index) => `<tspan x="131" y="${h(121 + index * 15)}">${h(line)}</tspan>`)).join('')}
          </text>
          <text x="131" y="153" text-anchor="middle" fill="${h(tone.ink)}" font-size="5.6" font-family="Arial, sans-serif">${h(short(medicine.subtitle, 23))}</text>
          <path d="M115 167C125 169 143 169 151 167" stroke="#d7ad76" stroke-opacity=".32" stroke-width="2" stroke-linecap="round"></path>
        </g>` : ''}

      ${medicine.pack === 'tube' ? `<g transform="rotate(12 130 106)">
          <path d="M88 35H176L165 156C164 162 158 165 153 165H111C105 165 100 161 99 156L88 35Z" fill="${h(`url(#${id}-plastic)`)}" stroke="#dce3dd" stroke-width=".8"></path>
          <path d="M91 55H174L169 110H96L91 55Z" fill="${h(tone.light)}"></path>
          <path d="M97 118H169L166 146H100L97 118Z" fill="${h(`url(#${id}-band)`)}"></path>
          <path d="M88 34H176V42H88V34Z" fill="#dce4df" stroke="#cbd6ce" stroke-width=".7"></path>
          ${(Array.from({ length: 19 }, (_, index) => `<path d="${h(`M${92 + index * 4.4} 35V40`)}" stroke="#b8c5bb" stroke-width=".7"></path>`)).join('')}
          <text x="131" y="66" text-anchor="middle" fill="${h(tone.ink)}" font-size="5" letter-spacing=".8" font-family="Arial, sans-serif">${h(short(medicine.manufacturer, 21).toUpperCase())}</text>
          <text text-anchor="middle" fill="${h(tone.ink)}" font-size="${h(lines.some(line => line.length > 11) ? 10 : 13)}" font-weight="700" letter-spacing="-.3" font-family="Arial, sans-serif">
            ${(nameLines(medicine.name, 11).map((line, index) => `<tspan x="132" y="${h(86 + index * 16)}">${h(line)}</tspan>`)).join('')}
          </text>
          <text x="132" y="133" text-anchor="middle" fill="${h(tone.ink)}" font-size="5.8" font-family="Arial, sans-serif">${h(short(medicine.subtitle, 24))}</text>
          <rect x="101" y="158" width="63" height="19" rx="3" fill="${h(`url(#${id}-plastic)`)}" stroke="#d2dbd3" stroke-width=".8"></rect>
          <path d="M103 163H162" stroke="#c7d2c9" stroke-width=".8"></path>
          <path d="M96 45L106 153" stroke="#fff" stroke-width="2" opacity=".7"></path>
        </g>` : ''}

      ${medicine.pack === 'spray' ? `<g transform="rotate(-5 131 102)">
          <rect x="113" y="47" width="36" height="38" rx="3" fill="${h(`url(#${id}-plastic)`)}" stroke="#d9e0db" stroke-width=".8"></rect>
          <path d="M118 34H140C144 34 148 37 148 42V52H113V44C113 38 115 34 118 34Z" fill="#fdfefb" stroke="#d3ddd5" stroke-width=".8"></path>
          <path d="M139 35H171C175 35 178 37 178 41V45H139V35Z" fill="${h(`url(#${id}-plastic)`)}" stroke="#d9e0db" stroke-width=".8"></path>
          <path d="M172 38V43" stroke="${h(tone.ink)}" stroke-width="2"></path>
          <path d="M115 77H150C164 77 173 87 173 100V163C173 171 167 176 131 176C95 176 89 171 89 163V100C89 87 100 77 115 77Z" fill="${h(`url(#${id}-plastic)`)}" stroke="#d5dfd7" stroke-width=".8"></path>
          <path d="M91 105H171V158C150 161 110 161 91 158V105Z" fill="#fbfdfb"></path>
          <path d="M91 142H171V158C150 161 110 161 91 158V142Z" fill="${h(`url(#${id}-band)`)}"></path>
          <path d="M91 105H171V110H91V105Z" fill="${h(tone.ink)}"></path>
          <text x="131" y="98" text-anchor="middle" fill="${h(tone.ink)}" font-size="5.3" letter-spacing="1" font-family="Arial, sans-serif">${h(short(medicine.manufacturer, 20).toUpperCase())}</text>
          <text text-anchor="middle" fill="${h(tone.ink)}" font-size="${h(lines.some(line => line.length > 11) ? 10 : 13)}" font-weight="700" letter-spacing="-.3" font-family="Arial, sans-serif">
            ${(nameLines(medicine.name, 11).map((line, index) => `<tspan x="131" y="${h(125 + index * 14)}">${h(line)}</tspan>`)).join('')}
          </text>
          <text x="131" y="153" text-anchor="middle" fill="${h(tone.ink)}" font-size="5.8" font-family="Arial, sans-serif">${h(short(medicine.subtitle, 24))}</text>
          <path d="M99 91C96 96 96 106 96 114" stroke="#fff" stroke-width="3" stroke-linecap="round"></path>
          <path d="M115 169H147" stroke="#fff" stroke-width="1.7" stroke-linecap="round" opacity=".8"></path>
        </g>` : ''}
    </svg>`;
}
