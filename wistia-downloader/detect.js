// ページ(と各 iframe)に注入され、Wistia のメディア ID を収集して返す。
// chrome.scripting.executeScript の戻り値として最後の式の値が使われる。
(() => {
  const ids = new Set();
  const ID = "([a-z0-9]{10})";
  const patterns = [
    new RegExp(`wistia_async_${ID}`, "gi"),
    new RegExp(`wistia\\.(?:com|net)/embed/(?:iframe|medias)/${ID}`, "gi"),
    new RegExp(`wistia\\.(?:com|net)/medias/${ID}`, "gi"),
    new RegExp(`wvideo=${ID}`, "gi"),
  ];
  const scan = (text) => {
    if (!text) return;
    for (const re of patterns) {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(text))) ids.add(m[1].toLowerCase());
    }
  };

  // 現在のフレーム URL(fast.wistia.net/embed/iframe/xxx の中で実行された場合など)
  scan(location.href);

  // 新しい Web Component 形式: <wistia-player media-id="xxx">
  document.querySelectorAll("wistia-player[media-id]").forEach((el) => {
    ids.add(el.getAttribute("media-id").toLowerCase());
  });
  document.querySelectorAll("[data-wistia-id]").forEach((el) => {
    ids.add(el.getAttribute("data-wistia-id").toLowerCase());
  });

  // クラス名・iframe/script の src・リンク
  document.querySelectorAll("[class*='wistia_async_']").forEach((el) => scan(el.className));
  document.querySelectorAll("iframe[src], script[src], a[href], link[href]").forEach((el) => {
    scan(el.src || el.href);
  });

  // Wistia の JS API が使える場合はそこからも取得
  try {
    const api = window.Wistia && window.Wistia.api && window.Wistia.api.all;
    if (typeof api === "function") {
      for (const v of api()) {
        const id = v.hashedId && v.hashedId();
        if (id) ids.add(String(id).toLowerCase());
      }
    }
  } catch (_) {}

  // 最後の手段: インラインスクリプトの中身
  document.querySelectorAll("script:not([src])").forEach((s) => scan(s.textContent));

  return [...ids].filter((id) => /^[a-z0-9]{10}$/.test(id));
})();
