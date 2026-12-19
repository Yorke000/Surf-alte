// 投稿用のデモ動画(縦長 1080x1920)と静止画(1080x1350)を撮る。
//   surf-feel-web --offline --port 8791   (別のターミナルで起動しておく)
//   node tools/demo_video.js <ja|en|zh-TW> <出力フォルダ/raw>
// 出力は webm。標準出力の mark〜total(ミリ秒)の区間を ffmpeg で mp4 に切り出す:
//   ffmpeg -ss <mark秒> -i <webm> -t <長さ秒> -vf fps=30,format=yuv420p -c:v libx264 -crf 20 -movflags +faststart out.mp4
const { chromium } = require('playwright');
const L = {
  ja: {
    locale: 'ja-JP',
    text: '頭サイズの波で、ハイラインをただ走ってるだけで最高だった。何もしないでトリムが決まる感じ',
    caps: ['一番気持ちよかった波を、言葉にする', 'その「フィール」を6つの軸で読み取る', '合うボードとフィンが出てくる', '無料・登録なし  surf-feel.onrender.com'],
  },
  en: {
    locale: 'en-US',
    text: 'Head-high wave, I was just running a high line and it was perfect. The trim locked in without me doing anything',
    caps: ['Describe the best wave you ever rode', 'We read the feel on six axes', 'Get the board and fins that match', 'Free  ·  surf-feel.onrender.com'],
  },
  'zh-TW': {
    locale: 'zh-TW',
    text: '一人高的浪，只是在高線上一直滑就超棒。什麼都不用做，trim 就自己到位的感覺',
    caps: ['把最舒服的那道浪寫下來', '用六個軸解讀那個「感覺」', '推薦適合你的板和舵', '免費、不用註冊  surf-feel.onrender.com'],
  },
};
(async () => {
  const lang = process.argv[2], out = process.argv[3];
  const c = L[lang];
  const b = await chromium.launch();
  const ctx = await b.newContext({
    viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1, locale: c.locale, hasTouch: true,
    recordVideo: { dir: out, size: { width: 1080, height: 1920 } },
  });
  const p = await ctx.newPage();
  await p.goto(`http://127.0.0.1:8791/?lang=${lang}`);
  // 字幕(動画の中だけ。アプリには入れない)
  await p.addStyleTag({ content: `
    #cap { position: fixed; left: 12px; right: 12px; bottom: 18px; z-index: 99; padding: 12px 16px; border-radius: 16px;
      background: rgba(36,64,74,.92); color: #fffaf2; font: 600 16px/1.45 -apple-system, "Noto Sans CJK JP", "Noto Sans JP", sans-serif;
      text-align: center; opacity: 0; transition: opacity .35s; box-shadow: 0 8px 24px rgba(0,0,0,.18); }
    #cap.on { opacity: 1; }
    html { zoom: 3; scroll-behavior: smooth; } .topbar select { visibility: hidden; }
    /* 画面幅 360px のスマホと同じ並びにする(拡大しているので、幅の判定を上書き) */
    .hero { height: 130px !important; } .aux { grid-template-columns: 1fr !important; }
    .fb-choices { grid-template-columns: 1fr !important; } .share-row { grid-template-columns: repeat(2, 1fr) !important; }` });
  await p.evaluate(() => { const d = document.createElement('div'); d.id = 'cap'; document.body.appendChild(d); });
  // 公開版と同じ表示にする(ローカル用の注意書きを出さない)
  await p.waitForTimeout(300);
  await p.evaluate(() => { isPublic = true; document.getElementById('privacy').hidden = false; applyLang(); });
  const cap = async (s) => { await p.evaluate((s) => { const d = document.getElementById('cap'); d.classList.remove('on'); setTimeout(() => { d.textContent = s; d.classList.add('on'); }, 200); }, s); };
  const scrollTo = (sel, off = 12) => p.evaluate(([sel, off]) => { const el = document.querySelector(sel); el.style.scrollMarginTop = off + 'px'; el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, [sel, off]);
  const t0 = Date.now();
  await p.waitForTimeout(700);
  const mark = Date.now() - t0;           // ここより前は切り落とす
  await cap(c.caps[0]);
  await p.waitForTimeout(1500);
  await scrollTo('label[for="text"]', 10);
  await p.waitForTimeout(700);
  await p.locator('#text').pressSequentially(c.text, { delay: lang === 'en' ? 28 : 62 });
  await p.waitForTimeout(700);
  await scrollTo('#submit', 420);
  await p.waitForTimeout(600);
  await p.locator('#submit').tap();
  await cap(c.caps[1]);
  await p.waitForSelector('#result', { state: 'visible' });
  await p.waitForTimeout(3200);
  await cap(c.caps[2]);
  await scrollTo('#primary-name', 70);
  await p.waitForTimeout(3000);
  await scrollTo('#secondary-name', 220);
  await p.waitForTimeout(2200);
  await cap(c.caps[3]);
  await scrollTo('#share-card', 60);
  await p.waitForTimeout(2600);
  const total = Date.now() - t0;
  // 静止画(4:5)。字幕は消す
  await p.evaluate(() => { document.getElementById('cap').style.display = 'none'; document.documentElement.style.scrollBehavior = 'auto'; });
  await p.setViewportSize({ width: 1080, height: 1350 });
  const jump = (sel, off) => p.evaluate(([sel, off]) => { const el = document.querySelector(sel); el.style.scrollMarginTop = off + 'px'; el.scrollIntoView({ behavior: 'instant', block: 'start' }); }, [sel, off]);
  await jump('#result', 14);
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${out}/../${lang}-1-feel.png` });
  await jump('#primary-name', 62);
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${out}/../${lang}-2-board.png` });
  await ctx.close();
  const path = await p.video().path();
  console.log(JSON.stringify({ lang, path, mark, total }));
  await b.close();
})();
