/*
 * 分辨率选择器+ — 比例模式联动 + 缩略图显示优化
 *
 * 一、比例模式联动：
 *   自由 / 近似约束两种模式下，目标比例由上游图片决定，用户手选「宽高比」不应生效。
 *   但下游画布前端 upstreamParam 优先读上游「宽高比」widget 的显示值算画布尺寸，
 *   因此禁用该下拉并回填匹配档位，保证节点显示 = 后端输出 = 画布尺寸。
 *   直接操作 LiteGraph widget 属性，不依赖 DOM 属性选择器。
 *
 * 二、缩略图优化（v1.13）：
 *   原来节点把输出图按整块高度画出来，竖图会撑得很高。现在改成：
 *   - 自己接管「$$canvas-image-preview」这个官方预览 widget（同名占位，官方不再叠加自己的大图）；
 *   - 只画一个小缩略图 + 「输出分辨率 1024 × 1024 / 1.0 MP · 1:1」文字；
 *   - 新增「显示缩略图」开关（随工作流保存，默认开），关掉后该行高度为 0，节点变矮；
 *   - 节点高度按内容自适应（computeSize），不再保留历史保存的过高尺寸。
 *   注意：节点仍保留 imgs（输出图元素），画布底图仍从上游 imgs[0] 取图，功能不受影响。
 */
import { app } from "../../../scripts/app.js";

const NODE_CLASS = "ResolutionSelectorPlusV2";
const DISPLAY_TITLE = "分辨率选择器+";
const isTargetType = (t) => t === NODE_CLASS;
const MODE_FREE = "自由(读图片精确比例)";
const MODE_NEAREST = "近似约束(图片匹配8档)";
const LOCKED_MODES = new Set([
  MODE_FREE, MODE_NEAREST,
  "自动(读图片精确比例)", // v1.5~1.8 旧名兼容
  "近似(约束到8档)",
]);
const ASPECT_TABLE = {
  "1:1 正方形": [1, 1],
  "2:3 竖屏": [2, 3],
  "3:2 横屏": [3, 2],
  "3:4 竖屏": [3, 4],
  "4:3 横屏": [4, 3],
  "9:16 竖屏": [9, 16],
  "16:9 横屏": [16, 9],
  "21:9 超宽屏": [21, 9],
};
const LABEL_AUTO = "宽高比(自动映射)";
const LABEL_MANUAL = "宽高比";
const sizeCache = new Map();

// ---- 缩略图相关常量 ----
const TOGGLE_NAME = "显示缩略图";
const PREVIEW_WIDGET_NAME = "$$canvas-image-preview"; // 与官方同名，官方见到即不再添加自己的预览
const THUMB_H = 100; // 缩略图整行高度
const THUMB_PAD_X = 10;
const THUMB_BOX_PAD = 8;
const FONT_STACK = "Inter, 'Microsoft YaHei', 'PingFang SC', sans-serif";

function getWidget(node, name) {
  return (node.widgets || []).find((w) => w && w.name === name) || null;
}

function matchAspect(w, h) {
  if (!w || !h || w <= 0 || h <= 0) return null;
  const ratio = w / h;
  let best = null, bestErr = null;
  for (const [label, [wr, hr]] of Object.entries(ASPECT_TABLE)) {
    const err = Math.abs(Math.log((wr / hr) / ratio));
    if (bestErr === null || err < bestErr) { best = label; bestErr = err; }
  }
  return best;
}

function loadImageDims(info) {
  return new Promise((resolve) => {
    try {
      const params = new URLSearchParams({
        filename: info.filename,
        subfolder: info.subfolder || "",
        type: info.type || "input",
      });
      const img = new Image();
      img.onload = () => resolve([img.naturalWidth, img.naturalHeight]);
      img.onerror = () => resolve(null);
      img.src = "/api/view?" + params.toString();
    } catch (e) { resolve(null); }
  });
}

async function probeImageSize(origin) {
  if (!origin) return null;
  const key = String(origin.id) + ":" + String((origin.widgets || []).length);
  if (sizeCache.has(key)) return sizeCache.get(key);
  let dims = null;
  try {
    const out = app.nodeOutputs && app.nodeOutputs[origin.id];
    const info = out && ((out.images && out.images[0]) || (out.gifs && out.gifs[0]));
    if (info && info.filename) dims = await loadImageDims(info);
  } catch (e) {}
  if (!dims) {
    for (const w of (origin.widgets || [])) {
      const v = typeof w.value === "string" ? w.value : "";
      if (/\.(png|jpe?g|webp|gif|bmp)$/i.test(v)) {
        dims = await loadImageDims({ filename: v, subfolder: "", type: "input" });
        if (dims) break;
      }
    }
  }
  if (dims) sizeCache.set(key, dims);
  return dims;
}

function upstreamImageNode(node) {
  try {
    const inp = (node.inputs || []).find((i) => i && i.name === "图像");
    if (!inp || inp.link == null) return null;
    const link = app.graph && app.graph.links && app.graph.links[inp.link];
    if (!link) return null;
    return app.graph.getNodeById ? app.graph.getNodeById(link.origin_id) : null;
  } catch (e) { return null; }
}

function syncNode(node, autoFill) {
  if (!node || !isTargetType(node.type)) return;
  ensureThumbUI(node);
  // 旧版存的是布尔 true/false，这里统一成「显示/隐藏」
  const tg = getWidget(node, TOGGLE_NAME);
  if (tg && typeof tg.value !== "string") tg.value = tg.value === false ? "隐藏" : "显示";
  syncThumbState(node);
  const modeWidget = getWidget(node, "比例模式");
  const aspectWidget = getWidget(node, "宽高比");
  if (!modeWidget || !aspectWidget) return;
  const mode = String(modeWidget.value || "");
  const locked = LOCKED_MODES.has(mode);
  aspectWidget.disabled = locked;
  aspectWidget.label = locked ? LABEL_AUTO : LABEL_MANUAL;
  node.setDirtyCanvas && node.setDirtyCanvas(true, false);
  if (!locked || !autoFill) return;
  const origin = upstreamImageNode(node);
  if (!origin) return;
  probeImageSize(origin).then((dims) => {
    if (!dims) return;
    const matched = matchAspect(dims[0], dims[1]);
    if (matched && aspectWidget.value !== matched) {
      aspectWidget.value = matched;
      if (typeof aspectWidget.callback === "function") aspectWidget.callback(matched);
      node.setDirtyCanvas && node.setDirtyCanvas(true, true);
    }
  }).catch(() => {});
}

/* ======================================================================
 * 缩略图：UI 搭建、尺寸自适应、绘制
 * ==================================================================== */

function thumbEnabled(node) {
  const t = getWidget(node, TOGGLE_NAME);
  if (!t) return true; // 默认开
  const v = t.value;
  return !(v === false || v === "隐藏" || v === "关" || v === "false");
}

function thumbImage(node) {
  const imgs = node.imgs;
  return imgs && imgs.length ? imgs[0] : null;
}

function thumbVisible(node) {
  return thumbEnabled(node) && !!thumbImage(node);
}

function thumbStateKey(node) {
  const img = thumbImage(node);
  const d = Array.isArray(node._jencOutSize) ? node._jencOutSize.join("x") : "";
  return (thumbVisible(node) ? "1" : "0") + "|" + (img ? "img" : "-") + "|" + d;
}

/** 节点高度按内容收紧：缩略图开/关、首次出图、加载工作流后都执行一次。 */
function fitNodeHeight(node) {
  try {
    if (!node || typeof node.computeSize !== "function" || !node.size) return;
    const cs = node.computeSize();
    const minH = Array.isArray(cs) ? cs[1] : (cs && cs[1]);
    if (!Number.isFinite(minH) || minH <= 0) return;
    const w = Math.max(120, Math.round(node.size[0] || (Array.isArray(cs) ? cs[0] : 303)));
    const h = Math.round(minH);
    if (Math.abs(node.size[1] - h) < 1 && Math.round(node.size[0]) === w) return;
    node.setSize([w, h]);
  } catch (e) {}
}

function scheduleFit(node, delay) {
  try {
    if (node._rsFitTimer) clearTimeout(node._rsFitTimer);
    node._rsFitTimer = setTimeout(() => {
      node._rsFitTimer = null;
      fitNodeHeight(node);
    }, typeof delay === "number" ? delay : 30);
  } catch (e) {}
}

function ensureThumbUI(node) {
  if (!node || !isTargetType(node.type) || node._rsThumbUI) return;
  if (typeof node.addWidget !== "function" || typeof node.addCustomWidget !== "function") return;
  if (getWidget(node, TOGGLE_NAME)) { node._rsThumbUI = true; return; }
  node._rsThumbUI = true;

  // 1) 开关（下拉二选一，中文「显示/隐藏」；随工作流保存；老工作流没有这个值默认显示）
  let toggle = null;
  try {
    toggle = node.addWidget("combo", TOGGLE_NAME, "显示", (v) => {
      if (node._rsThumbUI !== true) return;
      scheduleFit(node, 0);
      scheduleFit(node, 60);
      scheduleFit(node, 240);
    }, { values: ["显示", "隐藏"] });
    if (toggle) toggle.serialize = true;
  } catch (e) {}

  // 2) 同名占位预览 widget：只画小缩略图 + 分辨率文字；关闭时高度 0
  try {
    const widget = {
      name: PREVIEW_WIDGET_NAME,
      type: "custom",
      value: "",
      serialize: false,
      y: 0,
      options: {
        serialize: false,
        surfaces: { canvas: "shown", vueNode: "never", panel: "never" },
      },
      computeLayoutSize() {
        if (!thumbVisible(node)) return { minHeight: 0, minWidth: 1, maxHeight: 0 };
        return { minHeight: THUMB_H, minWidth: 1, maxHeight: THUMB_H };
      },
      drawWidget(ctx, opts) {
        const y = typeof this?.y === "number" ? this.y : 0;
        const h = typeof this?.computedHeight === "number" && this.computedHeight > 0
          ? this.computedHeight : THUMB_H;
        const w = (opts && opts.width) || (node.size && node.size[0]) || 303;
        drawThumbnail(ctx, node, y, h, w);
      },
      // 旧式 LegacyWidget 兜底：若引擎走 draw(ctx,node,width,y,height) 这条路
      draw(ctx, _node, width, y) {
        const self = this || {};
        const yy = typeof self.y === "number" ? self.y : y;
        const hh = typeof self.computedHeight === "number" && self.computedHeight > 0
          ? self.computedHeight : THUMB_H;
        drawThumbnail(ctx, node, yy, hh, width || (node.size && node.size[0]) || 303);
      },
    };
    node.addCustomWidget(widget);
  } catch (e) {}

  scheduleFit(node, 60);
  scheduleFit(node, 300);
}

function syncThumbState(node) {
  try {
    const key = thumbStateKey(node);
    if (key === node._rsThumbKey) return;
    node._rsThumbKey = key;
    scheduleFit(node, 0);
    scheduleFit(node, 120);
    if (node.graph && node.graph.setDirtyCanvas) node.graph.setDirtyCanvas(true, false);
  } catch (e) {}
}

function rrPath(ctx, x, y, w, h, r) {
  if (typeof ctx.roundRect === "function") {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, r);
    return;
  }
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
}

function gcd(a, b) {
  a = Math.abs(Math.round(a)); b = Math.abs(Math.round(b));
  while (b) { const t = a % b; a = b; b = t; }
  return a || 1;
}

function ratioText(w, h) {
  const g = gcd(w, h);
  const rw = w / g, rh = h / g;
  if (rw <= 32 && rh <= 32) return rw + ":" + rh;
  return (w / h).toFixed(2) + ":1";
}

function drawThumbnail(ctx, node, y, height, width) {
  const img = thumbImage(node);
  if (!img || !thumbVisible(node)) return;
  const H = Math.max(THUMB_H, Math.round(height || THUMB_H));
  const W = width || (node.size && node.size[0]) || 303;
  const x0 = THUMB_PAD_X;
  const w0 = W - THUMB_PAD_X * 2;
  if (w0 < 60) return;

  ctx.save();
  ctx.globalAlpha = 1;
  ctx.filter = "none";

  // 外卡片
  rrPath(ctx, x0, y, w0, H, 10);
  ctx.fillStyle = "rgba(255,255,255,0.045)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.09)";
  ctx.lineWidth = 1;
  ctx.stroke();

  // 缩略图方框
  const box = Math.min(H - THUMB_BOX_PAD * 2, 96);
  const bx = x0 + THUMB_BOX_PAD;
  const by = y + (H - box) / 2;
  ctx.save();
  rrPath(ctx, bx, by, box, box, 8);
  ctx.fillStyle = "rgba(0,0,0,0.38)";
  ctx.fill();
  ctx.clip();
  const nw = img.naturalWidth || img.width || 0;
  const nh = img.naturalHeight || img.height || 0;
  if (nw > 0 && nh > 0) {
    const s = Math.min(box / nw, box / nh);
    const dw = nw * s, dh = nh * s;
    ctx.drawImage(img, bx + (box - dw) / 2, by + (box - dh) / 2, dw, dh);
  }
  ctx.restore();
  rrPath(ctx, bx, by, box, box, 8);
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.lineWidth = 1;
  ctx.stroke();

  // 文字块
  let dims = Array.isArray(node._jencOutSize) && node._jencOutSize.length === 2
    ? node._jencOutSize : [nw, nh];
  const rw = Math.round(Number(dims[0]) || 0);
  const rh = Math.round(Number(dims[1]) || 0);
  const tx = bx + box + 12;
  const avail = x0 + w0 - tx - 8;

  ctx.textAlign = "left";
  ctx.textBaseline = "alphabetic";

  ctx.fillStyle = "rgba(255,255,255,0.50)";
  ctx.font = "11px " + FONT_STACK;
  ctx.fillText("输出分辨率", tx, y + 31);

  if (rw > 0 && rh > 0) {
    ctx.fillStyle = "rgba(255,255,255,0.95)";
    let fontPx = 19;
    ctx.font = "600 " + fontPx + "px " + FONT_STACK;
    const text = rw + " × " + rh;
    if (avail > 30 && typeof ctx.measureText === "function") {
      const tw = ctx.measureText(text).width;
      if (tw > avail) fontPx = Math.max(12, Math.floor(fontPx * avail / tw));
    }
    ctx.font = "600 " + fontPx + "px " + FONT_STACK;
    ctx.fillText(text, tx, y + 57);

    const mp = (rw * rh) / 1e6;
    ctx.fillStyle = "rgba(255,255,255,0.42)";
    ctx.font = "11px " + FONT_STACK;
    ctx.fillText(mp.toFixed(2) + " MP · " + ratioText(rw, rh), tx, y + 76);
  } else {
    ctx.fillStyle = "rgba(255,255,255,0.35)";
    ctx.font = "12px " + FONT_STACK;
    ctx.fillText("运行后显示分辨率", tx, y + 56);
  }

  ctx.restore();
}

let running = false;
function syncAll() {
  try {
    const nodes = (app.graph && app.graph._nodes) || [];
    for (const n of nodes) syncNode(n, false);
  } catch (e) {}
  if (running) requestAnimationFrame(syncAll);
}

function start() {
  if (running) return;
  running = true;
  requestAnimationFrame(syncAll);
}

app.registerExtension({
  name: "ResolutionSelectorPlusV2.ModeLock",
  async setup() { start(); },
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (!nodeData || !isTargetType(nodeData.name)) return;
    start();
    for (const hook of ["onNodeCreated", "onConfigure", "onConnectionsChange", "onExecuted"]) {
      const prev = nodeType.prototype[hook];
      nodeType.prototype[hook] = function () {
        const r = prev && prev.apply(this, arguments);
        // 标题栏强制显示中文通用名，避免旧工作流或目录名带出旧前缀
        if (hook === "onNodeCreated" || hook === "onConfigure") {
          if (this.title !== DISPLAY_TITLE) {
            try { this.title = DISPLAY_TITLE; } catch (e) {}
          }
        }
        if (hook === "onConnectionsChange") sizeCache.clear();
        // v1.12：广播缩放后实际输出尺寸，下游画布底图坐标基准直接对齐，
        // 不再依赖预览图 naturalWidth；与 upstreamOutDims() 的 _jencOutSize 约定一致。
        if (hook === "onExecuted") {
          const dims = arguments[0] && arguments[0].output && arguments[0].output.dims;
          if (Array.isArray(dims) && dims.length === 2 && +dims[0] > 0 && +dims[1] > 0) {
            this._jencOutSize = [+dims[0], +dims[1]];
          }
          scheduleFit(this, 0);
          scheduleFit(this, 200);
        }
        if (hook === "onConfigure") {
          // 加载工作流后，老工作流可能存着被大图撑高的尺寸：等布局完再收紧
          scheduleFit(this, 80);
          scheduleFit(this, 400);
        }
        syncNode(this, true);
        return r;
      };
    }
  },
});
