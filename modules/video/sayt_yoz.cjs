// Saytni telefon ekranidagidek silliq yozib oladi (kadrma-kadr skrinshot), keyin ffmpeg video qiladi.
//   node sayt_yoz.cjs <url> <chiqish_papka> <soniya> <playwright_yoli> <chromium_yoli>
// Natija: <papka>/kadrlar/*.jpg + <papka>/list.txt (ffmpeg concat) + <papka>/desk.png (kompyuter ko'rinishi)
const fs = require('fs');
const [, , url, out, secArg, pwPath, chrome] = process.argv;
const { chromium } = require(pwPath);
const SEC = Math.max(3, Number(secArg) || 6);
const FPS = 30;

(async () => {
  const dir = `${out}/kadrlar`; fs.mkdirSync(dir, { recursive: true });
  const b = await chromium.launch({ executablePath: chrome || undefined });
  let n = 0; const list = [];
  try {
    // kompyuter ko'rinishi
    const d = await (await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5 })).newPage();
    await d.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 }); await d.waitForLoadState('load', { timeout: 15000 }).catch(() => {}); await d.waitForTimeout(3500);
    await d.screenshot({ path: `${out}/desk.png` });

    const p = await (await b.newContext({ viewport: { width: 390, height: 693 }, deviceScaleFactor: 1080 / 390, isMobile: true, hasTouch: true })).newPage();
    await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 }); await p.waitForLoadState('load', { timeout: 15000 }).catch(() => {}); await p.waitForTimeout(4000);
    // bloklar ekranga kirganda yuklanadi/paydo bo'ladi: sekin aylantirib hammasini ochib chiqamiz
    const H = await p.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y < Math.min(H, 26000); y += 350) { await p.evaluate(v => window.scrollTo(0, v), y); await p.waitForTimeout(260); }
    await p.evaluate(() => window.scrollTo(0, 0)); await p.waitForTimeout(1500);
    await p.addStyleTag({ content: 'html{scroll-behavior:auto!important} *::-webkit-scrollbar{display:none} [data-aos]{opacity:1!important;transform:none!important}' });
    // aylantirganda asta paydo bo'ladigan bloklar (reveal/fade-in) yozuvda bo'sh ko'rinmasin: hammasini darhol ochamiz
    await p.evaluate(() => {
      for (const el of document.querySelectorAll('main *, section *, footer *, article *')) {
        const cs = getComputedStyle(el);
        if (cs.position === 'fixed' || el.closest('nav, dialog, [role=dialog], [aria-hidden=true]')) continue;
        if (parseFloat(cs.opacity) < 0.05 || (cs.transform !== 'none' && parseFloat(cs.opacity) < 1)) {
          el.style.setProperty('transition', 'none', 'important');
          el.style.setProperty('opacity', '1', 'important');
          el.style.setProperty('transform', 'none', 'important');
        }
      }
    });
    await p.waitForTimeout(300);

    const shot = async (hold = 1) => { const f = `${dir}/f${String(n++).padStart(4, '0')}.jpg`; await p.screenshot({ path: f, type: 'jpeg', quality: 90 }); for (let i = 0; i < hold; i++) list.push(f); };
    const hold = async s => { const k = Math.max(1, Math.round(s * FPS / 3)); for (let i = 0; i < k; i++) await shot(3); };
    const scroll = async (from, to, s) => {
      const k = Math.max(2, Math.round(s * FPS / 2));
      for (let i = 1; i <= k; i++) { const t = i / k; const e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; await p.evaluate(v => window.scrollTo(0, v), from + (to - from) * e); await p.waitForTimeout(25); await shot(2); }
    };
    // to'xtash nuqtalari: sahifani ekran-ekran tekshirib, mazmuni ko'p (matn/rasm) joylarni tanlaymiz; bo'sh joylar tashlanadi
    const vh = await p.evaluate(() => innerHeight);
    const maxY = await p.evaluate(() => document.documentElement.scrollHeight - innerHeight);
    const score = () => p.evaluate(() => {
      let s = 0; const W = innerWidth, Hh = innerHeight;
      for (let i = 1; i <= 6; i++) for (let j = 1; j <= 10; j++) {
        const e = document.elementFromPoint(W * i / 7, Hh * j / 11); if (!e) continue;
        const cs = getComputedStyle(e); if (parseFloat(cs.opacity) < 0.3) continue;
        const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1);
        if (own || /^(IMG|VIDEO|CANVAS|SVG|PICTURE|BUTTON|INPUT)$/i.test(e.tagName) || cs.backgroundImage !== 'none') s++;
      }
      return s;
    });
    const cands = [];
    for (let y = Math.round(vh * 0.85); y < Math.min(maxY, 24000); y += Math.round(vh * 0.85)) {
      await p.evaluate(v => window.scrollTo(0, v), y); await p.waitForTimeout(450);
      cands.push({ y, s: await score() });
    }
    await p.evaluate(() => window.scrollTo(0, 0)); await p.waitForTimeout(600);
    const good = cands.filter(c => c.s >= 9 && c.y < maxY - vh * 0.9);  // footer (eng past) kerak emas
    const stops = (good.length ? good : cands.sort((x, z) => z.s - x.s).slice(0, 3).sort((x, z) => x.y - z.y)).map(c => c.y);
    if (!stops.length) stops.push(Math.min(maxY, vh));
    const first = Math.min(1.0, SEC * 0.15);
    await hold(first);
    // vaqtni to'xtash joylariga teng bo'lamiz: har biri 0.7 s aylantirish + kamida 1.0 s turish
    const k = Math.max(1, Math.min(stops.length, Math.floor((SEC - first) / 1.7)));
    const pick = [...Array(k).keys()].map(i => stops[Math.round(i * (stops.length - 1) / Math.max(1, k - 1))]);
    const dwell = (SEC - first) / k - 0.7;
    let cur = 0;
    for (const y of pick) {
      // uzoq masofada oraliq (hali chizilmagan) bo'sh joylar ko'rinmasin: yaqiniga sakrab, mazmun chizilishini kutib, qolganini silliq aylantiramiz
      if (y - cur > vh * 0.7) { cur = Math.round(y - vh * 0.45); await p.evaluate(v => window.scrollTo(0, v), cur); await p.waitForTimeout(700); }
      await scroll(cur, y, 0.7); cur = y; await p.waitForTimeout(400); await hold(Math.max(0.4, dwell - 0.05));
    }
    const left = SEC - list.length / FPS;
    if (left > 0.04) await hold(left);
  } finally { await b.close(); }
  fs.writeFileSync(`${out}/list.txt`, list.map(f => `file '${f}'\nduration ${1 / FPS}`).join('\n') + `\nfile '${list[list.length - 1]}'\n`);
  console.log(JSON.stringify({ kadrlar: list.length, soniya: list.length / FPS }));
})().catch(e => { console.error(e.message); process.exit(1); });
