const statusEl = document.getElementById("status");
const listEl = document.getElementById("videos");
const seen = new Set();

const MEDIA_ID_RE = /^[a-z0-9]{10}$/i;
const URL_ID_RE = /(?:wistia_async_|embed\/(?:iframe|medias)\/|\/medias\/|wvideo=)([a-z0-9]{10})/i;

function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("error", isError);
}

function formatSize(bytes) {
  if (!bytes) return "";
  const mb = bytes / 1024 / 1024;
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`;
}

function formatDuration(sec) {
  if (!sec) return "";
  const s = Math.round(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

function sanitizeFilename(name) {
  return (name || "wistia-video")
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 150) || "wistia-video";
}

// Wistia の配信 URL は .bin で返るので、実際のコンテナ拡張子に置き換える
function assetUrl(asset) {
  const ext = asset.ext || asset.container || "mp4";
  return asset.url.replace(/\.bin(\?|$)/, `.${ext}$1`);
}

async function fetchMedia(id) {
  const res = await fetch(`https://fast.wistia.com/embed/medias/${id}.json`, {
    credentials: "omit",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  if (data.error || !data.media) {
    throw new Error(data.error === true ? "非公開またはパスワード保護された動画です" : String(data.error || "メディア情報を取得できません"));
  }
  return data.media;
}

function downloadableAssets(media) {
  return (media.assets || [])
    .filter((a) => a.url && !/image|storyboard/i.test(a.type || "") && a.container !== "m3u8")
    .sort((a, b) => {
      // オリジナルを先頭に、その後は高解像度順
      if (a.type === "original") return -1;
      if (b.type === "original") return 1;
      return (b.height || 0) - (a.height || 0) || (b.size || 0) - (a.size || 0);
    });
}

function assetLabel(a) {
  const parts = [a.display_name || a.type];
  if (a.width && a.height) parts.push(`${a.width}×${a.height}`);
  if (a.ext || a.container) parts.push(a.ext || a.container);
  if (a.size) parts.push(formatSize(a.size));
  return parts.join(" · ");
}

function renderVideo(id) {
  const li = document.createElement("li");
  li.className = "video";
  li.innerHTML = `
    <div class="top">
      <img alt="">
      <div class="meta">
        <div class="title"></div>
        <div class="sub"></div>
      </div>
    </div>`;
  li.querySelector(".title").textContent = id;
  li.querySelector(".sub").textContent = "読み込み中…";
  listEl.appendChild(li);

  fetchMedia(id)
    .then((media) => {
      const assets = downloadableAssets(media);
      const thumb = (media.assets || []).find((a) => a.type === "still_image");
      if (thumb) li.querySelector("img").src = thumb.url.replace(/\.bin(\?|$)/, ".jpg$1");
      li.querySelector(".title").textContent = media.name || id;
      li.querySelector(".sub").textContent = [`ID: ${id}`, formatDuration(media.duration)]
        .filter(Boolean)
        .join(" · ");

      if (!assets.length) throw new Error("ダウンロード可能なファイルが見つかりません");

      const row = document.createElement("div");
      row.className = "row";
      const select = document.createElement("select");
      assets.forEach((a, i) => {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = assetLabel(a);
        select.appendChild(opt);
      });
      const btn = document.createElement("button");
      btn.className = "primary";
      btn.textContent = "ダウンロード";
      btn.addEventListener("click", async () => {
        const a = assets[Number(select.value)];
        const ext = a.ext || a.container || "mp4";
        const quality = a.height ? `${a.height}p` : a.type;
        btn.disabled = true;
        try {
          await chrome.downloads.download({
            url: assetUrl(a),
            filename: `${sanitizeFilename(media.name)} (${quality}).${ext}`,
            saveAs: false,
          });
          btn.textContent = "開始しました";
        } catch (e) {
          btn.textContent = "失敗";
          showError(li, e.message);
        } finally {
          setTimeout(() => {
            btn.disabled = false;
            btn.textContent = "ダウンロード";
          }, 1500);
        }
      });
      row.append(select, btn);
      li.appendChild(row);
    })
    .catch((e) => showError(li, e.message));
}

function showError(li, message) {
  let err = li.querySelector(".err");
  if (!err) {
    err = document.createElement("div");
    err.className = "err";
    li.appendChild(err);
  }
  err.textContent = message;
  if (li.querySelector(".sub").textContent === "読み込み中…") li.querySelector(".sub").textContent = "";
}

function addIds(ids) {
  let added = 0;
  for (const raw of ids) {
    const id = raw.toLowerCase();
    if (!MEDIA_ID_RE.test(id) || seen.has(id)) continue;
    seen.add(id);
    renderVideo(id);
    added++;
  }
  return added;
}

async function scan() {
  setStatus("スキャン中…");
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const ids = [];
  const fromUrl = tab && tab.url && tab.url.match(URL_ID_RE);
  if (fromUrl) ids.push(fromUrl[1]);

  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id, allFrames: true },
      files: ["detect.js"],
      world: "MAIN",
    });
    for (const r of results) if (Array.isArray(r.result)) ids.push(...r.result);
  } catch (e) {
    if (!ids.length) {
      setStatus("このページはスキャンできません。URL か ID を手動で入力してください。", true);
      return;
    }
  }

  addIds(ids);
  setStatus(
    seen.size
      ? `${seen.size} 件の Wistia 動画が見つかりました`
      : "Wistia 動画が見つかりません。再生ボタンを押してから再スキャンするか、URL / ID を入力してください。"
  );
}

document.getElementById("rescan").addEventListener("click", scan);

document.getElementById("manual").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = document.getElementById("manual-input");
  const value = input.value.trim();
  const m = value.match(URL_ID_RE);
  const id = m ? m[1] : value;
  if (!MEDIA_ID_RE.test(id)) {
    setStatus("有効な Wistia の URL または 10 文字のメディア ID を入力してください", true);
    return;
  }
  if (addIds([id])) {
    setStatus(`${seen.size} 件の Wistia 動画`);
  } else {
    setStatus("その動画はすでにリストにあります");
  }
  input.value = "";
});

scan();
