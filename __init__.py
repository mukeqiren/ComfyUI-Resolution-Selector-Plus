"""
分辨率选择器+ — 老式节点插件
========================================
通用分辨率节点：按 宽高比 + 百万像素 + 对齐倍数 算目标尺寸，接图时按比例缩放或裁剪。
六路输出：图像 / 宽度 / 高度 / 宽高比 / 百万像素 / 对齐倍数。
宽度、高度为 INT，图像为缩放后的 IMAGE，可用于任意下游；
宽高比、对齐倍数用选项列表类型输出，因此也能直连 ComfyUI_Josia_Lab 的
「Josia框选编辑」（可选对接，不装该插件也完全可用）。

为什么用老式节点（而不是新 schema io.ComfyNode）：
  想让「宽高比」「对齐倍数」两路输出能连到任何 combo 下拉输入。object_info 里
  这类输入的 input type 是**选项列表本身**（如 ["1:1 正方形", ...]），后端
  `validate_node_input` 校验 `received_type == input_type`：新 schema 的
  `io.Combo.Output` 序列化成字符串 "COMBO"，与选项列表不等 → 报「无效连接 / 输出为 COMBO」。
  老式节点 `RETURN_TYPES = (ASPECT_CHOICES, ...)` 输出的就是同一个列表对象，校验通过
  （`validate_node_input(list, list) == True`）。

输出与 Josia INPUT_TYPES 逐项同类型同取值（因此可直接对接）：
  宽高比   → list 选项（如 "3:2 横屏"）
  百万像素 → FLOAT
  对齐倍数 → list 选项（如 "16" 字符串）

尺寸公式与官方 ResolutionSelector / Josia resolve_dims 逐字一致。

版本: 1.12 (2026-12-23；输出自带临时预览图 + OUTPUT_NODE，图像输出可直连 Josia 画布底图)
历史:
  1.12 — 节点升级为 OUTPUT_NODE，run() 有图像输入时返回 {"ui":{"images":[...],"dims":[w,h]},"result":(...)}；
         前端 executed 自动生成 node.imgs，JosiaBBoxEdit「底图」直连即可实时显示，无需 PreviewImage 中转；
         mode_lock.js 在 onExecuted 时把 dims 广播到 _jencOutSize，画布坐标基准与缩放后图像严格一致。
  1.10 — 新增 web/js/mode_lock.js：自由 / 近似约束模式下禁用「宽高比」下拉（灰化不可手改），
         并从上游图像探测实际尺寸，按与后端一致的 8 档对数误差规则自动回填「宽高比」控件，
         使节点显示 = 后端输出 = Josia 画布尺寸；「使用宽高比」模式恢复可编辑。
         WEB_DIRECTORY = "./web" 暴露前端脚本。
  1.9 — 三种比例模式职责分离：
        · 自由(读图片精确比例)：忽略「宽高比」下拉，按图片精确 W/H 算目标尺寸，不形变；
        · 近似约束(图片匹配8档)：按图片比例匹配 8 档中最近一档，用该档比例算目标尺寸；
        · 使用宽高比(手选档位)：完全按手选「宽高比」下拉算目标尺寸（1:1 + 1MP ⇒ 1024×1024）。
        默认改为「使用宽高比(手选档位)」，同步迁移工作流里的旧模式名。

  1.8 — 修复「近似(约束到8档)」接图时无条件用源图匹配档覆盖手选「宽高比」的问题：
        现在该模式以手选档位为目标（1:1 + 1MP ⇒ 1024×1024），配合「适配方式」处理源图；
        「自动(读图片精确比例)」仍按源图精确比例。新增 optional「裁切水平位置」「裁切垂直位置」
        (-1~+1，0=居中)，裁剪时可选靠左/右/上/下及任意微调。
  1.7 — 输出顺序调整为 图像 / 宽度 / 高度 / 宽高比 / 百万像素 / 对齐倍数（「图像」置顶），同步迁移已保存工作流中该节点的输出连线索引。
  1.6 — 新增「适配方式」下拉：居中裁剪(不变形) / 拉伸填满(可能变形) / 等比缩放留黑边，默认居中裁剪。目标比例与源图不一致时（近似约束 8 档常见）按所选方式处理，避免意外拉伸。
  1.5 — 新增 optional「比例模式」：自动(读图片精确比例) / 近似(约束8档)。接图时按所选模式算目标尺寸并缩放输出图像；「宽高比」输出始终落在合法档位供 Josia combo 连线。
  1.4 — 接图时按图片精确 W/H 与目标百万像素/对齐倍数算出新尺寸，用 lanczos 缩放后输出「图像」；「宽高比」输出仍匹配最接近的预设档位供 Josia combo 连线。
  1.3 — 加 optional 图像输入与图像透传输出（已由 1.4 的缩放输出取代）。
  1.2 — 节点 ID 带 V2 后缀，与旧版 ResolutionSelectorPlusJosia 区分开，避免同名冲突
  1.1 — 老式节点修复 COMBO 校验，但仍沿用旧 ID ResolutionSelectorPlusJosia
  1.0 — 放通用插件里用新 schema COMBO 输出，后端校验拒连，已废弃
"""

# 与 Josia bbox_edit.py 的 ASPECT_TABLE / ASPECT_CHOICES / MULTIPLE_CHOICES 逐项一致
ASPECT_TABLE = {
    "1:1 正方形": (1, 1),
    "2:3 竖屏": (2, 3),
    "3:2 横屏": (3, 2),
    "3:4 竖屏": (3, 4),
    "4:3 横屏": (4, 3),
    "9:16 竖屏": (9, 16),
    "16:9 横屏": (16, 9),
    "21:9 超宽屏": (21, 9),
}
# 🔴 2026-12-01：Josia v0.2.1 给选项表加了「自定义」（走宽度/高度直填）。
# 老式节点的输出类型必须与下游 INPUT_TYPES 的选项列表**逐项全等**，
# 少一项后端就判「无效连接」，故这里同步补上（不参与比例计算，仅用于类型对齐）。
ASPECT_CHOICES = list(ASPECT_TABLE) + ["自定义"]
MULTIPLE_CHOICES = ["8", "16", "32", "64", "128"]
DEFAULT_ASPECT = "1:1 正方形"
DEFAULT_MULTIPLE = "16"

# 接图时的三种比例模式（各司其职，互不覆盖）
MODE_FREE = "自由(读图片精确比例)"
MODE_NEAREST = "近似约束(图片匹配8档)"
MODE_MANUAL = "使用宽高比(手选档位)"
MODE_CHOICES = [MODE_FREE, MODE_NEAREST, MODE_MANUAL]
DEFAULT_MODE = MODE_MANUAL  # 默认以手选「宽高比」为准，1:1 + 1MP ⇒ 1024×1024

# 目标比例与源图不一致时（近似约束 8 档常见）的图像适配方式
FIT_CHOICES = ["拉伸填满(可能轻微变形)", "居中裁剪(不变形)", "等比缩放留黑边"]
DEFAULT_FIT = FIT_CHOICES[0]  # 默认保持 1.5 行为，需要不变形可切到居中裁剪

# 「居中裁剪」时保留画面的哪一侧（一个下拉直接选方向）
CROP_DIR_CHOICES = ["居中", "靠上", "靠下", "靠左", "靠右"]
DEFAULT_CROP_DIR = "居中"


class ResolutionSelectorPlusJosiaV2:
    """通用分辨率选择器（老式节点）：输出宽度/高度/图像，宽高比与对齐倍数用选项列表类型，可直连 Josia框选编辑。"""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "宽高比": (ASPECT_CHOICES, {
                    "default": DEFAULT_ASPECT,
                    "tooltip": "目标宽高比。8 档预设，取值与 Josia框选编辑 的下拉项一致，可直接连过去。",
                }),
                "百万像素": ("FLOAT", {
                    "default": 1.0, "min": 0.1, "max": 16.0, "step": 0.1,
                    "tooltip": "目标总像素（百万）。1.0 ≈ 100 万像素。",
                }),
                "对齐倍数": (MULTIPLE_CHOICES, {
                    "default": DEFAULT_MULTIPLE,
                    "tooltip": "宽高对齐到该倍数的整数倍（字符串取值，与 Josia框选编辑 的下拉项一致）。",
                }),
                "比例模式": (MODE_CHOICES, {
                    "default": DEFAULT_MODE,
                    "tooltip": "仅在接入「图像」时生效，三种模式决定「目标尺寸」怎么算：\n"
                               "· 自由(读图片精确比例)：忽略「宽高比」下拉，按图片实际 W/H 精确比例算目标尺寸，不形变；\n"
                               "· 近似约束(图片匹配8档)：按图片比例匹配 8 档里最接近的一档，用该档比例算目标尺寸；\n"
                               "· 使用宽高比(手选档位)：完全以「宽高比」下拉为准，如 1:1 + 1.0 百万像素 ⇒ 1024×1024。\n"
                               "确定目标尺寸后，若与源图比例不同，按「适配方式」处理源图。\n"
                               "三种模式输出的「宽高比」均为合法档位，连到下拉输入（含 Josia）不会断开。",
                }),
                "适配方式": (FIT_CHOICES, {
                    "default": DEFAULT_FIT,
                    "tooltip": "仅在接入「图像」且目标比例与源图不一致时生效：\n"
                               "· 拉伸填满：直接缩放到目标宽高，可能轻微变形；\n"
                               "· 居中裁剪：先按目标比例裁切再缩放，不变形；保留哪一侧由下方「裁切方向」决定；\n"
                               "· 等比缩放留黑边：整图等比缩放后居中，四周补黑边，不丢内容也不变形。",
                }),
            },
            "optional": {
                "图像": ("IMAGE", {
                    "tooltip": "接「加载图像」等上游图像：按「比例模式」+「百万像素」+「对齐倍数」算出目标尺寸，缩放后的图像从「图像」输出。",
                }),
                "裁切方向": (CROP_DIR_CHOICES, {
                    "default": DEFAULT_CROP_DIR,
                    "tooltip": "仅「居中裁剪(不变形)」且源图与目标比例不一致时生效：\n"
                               "· 居中：裁掉两侧多余部分，保留中间；\n"
                               "· 靠上 / 靠下：源图偏高时保留上半身 / 下半身；\n"
                               "· 靠左 / 靠右：源图偏宽时保留左半边 / 右半边。\n"
                               "（源图偏宽只裁左右、偏高只裁上下，选另一个轴向自动按居中处理）",
                }),
            },
        }

    # 🔴 关键：输出类型必须是选项列表本身，不能是 "COMBO" 字符串，
    #    否则后端 validate_node_input 判定与 Josia 的 combo 输入不兼容而拒连。
    RETURN_TYPES = (
        "IMAGE",
        "INT",
        "INT",
        ASPECT_CHOICES,
        "FLOAT",
        MULTIPLE_CHOICES,
    )
    RETURN_NAMES = ("图像", "宽度", "高度", "宽高比", "百万像素", "对齐倍数")
    OUTPUT_TOOLTIPS = (
        "按「宽度×高度」缩放后的图像，可直连 Josia「底图」或后续图像节点。",
        "计算出的宽度像素。",
        "计算出的高度像素。",
        "「宽高比」选项（list 类型），可连任何 combo 下拉输入（含 Josia 的「宽高比」）。接图时始终输出合法档位（自由/近似为匹配档，手选模式为所选档）。",
        "目标总像素，FLOAT。可连任何接受 FLOAT 的输入（含 Josia 的「百万像素」）。",
        "「对齐倍数」选项（list 类型），可连任何 combo 下拉输入（含 Josia 的「对齐倍数」）。",
    )
    FUNCTION = "run"
    CATEGORY = "utilities"
    # v1.12：本节点既是尺寸/图像输出节点，也是预览输出节点（OUTPUT_NODE）。
    # JosiaBBoxEdit 的「底图」前端只认上游 executed 消息里的 ui.images 生成的 imgs，
    # 因此这里必须自己产出临时预览图，否则「图像」直连「底图」时画布不显示底图。
    OUTPUT_NODE = True

    @staticmethod
    def _aspect_from_image(image):
        """从 IMAGE tensor (B,H,W,C) 读尺寸，匹配最接近的 ASPECT_CHOICES 档位。"""
        import math
        try:
            h, w = int(image.shape[1]), int(image.shape[2])
        except Exception:
            return None
        if h <= 0 or w <= 0:
            return None
        ratio = w / h
        best, best_err = None, None
        for label, (wr, hr) in ASPECT_TABLE.items():
            # 对数误差对横屏/竖屏对称，避免大比例档被绝对差值偏心
            err = abs(math.log((wr / hr) / ratio))
            if best_err is None or err < best_err:
                best, best_err = label, err
        return best

    @staticmethod
    def _resize_image(image, width, height):
        """按 IMAGE(B,H,W,C) 缩放到 (width, height)，用 lanczos（同 ComfyUI 官方 ImageScale）。"""
        if image is None:
            return None
        try:
            cur_h, cur_w = int(image.shape[1]), int(image.shape[2])
        except Exception:
            return image
        if cur_w == width and cur_h == height:
            return image
        x = image.permute(0, 3, 1, 2)
        try:
            import comfy.utils
            x = comfy.utils.common_upscale(x, width, height, "lanczos", "disabled")
        except ImportError:
            import torch.nn.functional as F
            x = F.interpolate(x, size=(height, width), mode="bicubic", align_corners=False)
        return x.permute(0, 2, 3, 1).contiguous()

    @staticmethod
    def _center_crop(image, width, height, direction=DEFAULT_CROP_DIR):
        """按目标宽高比裁切 IMAGE(B,H,W,C)，不变形。
        direction ∈ CROP_DIR_CHOICES：居中 / 靠上 / 靠下 / 靠左 / 靠右。
        源图偏宽时只裁左右（靠左/靠右生效）；偏高时只裁上下（靠上/靠下生效）。
        """
        try:
            h, w = int(image.shape[1]), int(image.shape[2])
        except Exception:
            return image
        if h <= 0 or w <= 0 or width <= 0 or height <= 0:
            return image
        src_ratio, dst_ratio = w / h, width / height
        if abs(src_ratio - dst_ratio) < 1e-6:
            return image
        d = str(direction)
        if src_ratio > dst_ratio:
            # 源图偏宽 → 裁左右
            nw = max(1, min(w, round(h * dst_ratio)))
            nh = h
            if d == "靠左":
                x0 = 0
            elif d == "靠右":
                x0 = w - nw
            else:
                x0 = (w - nw) // 2
            y0 = 0
        else:
            # 源图偏高 → 裁上下
            nh = max(1, min(h, round(w / dst_ratio)))
            nw = w
            if d == "靠上":
                y0 = 0
            elif d == "靠下":
                y0 = h - nh
            else:
                y0 = (h - nh) // 2
            x0 = 0
        x0 = max(0, min(w - nw, x0))
        y0 = max(0, min(h - nh, y0))
        return image[:, y0:y0 + nh, x0:x0 + nw, :]

    @staticmethod
    def _contain_pad(image, width, height):
        """整图等比缩放后居中放进 (width,height)，四周补黑边，不裁不拉伸。"""
        import torch
        try:
            h, w = int(image.shape[1]), int(image.shape[2])
        except Exception:
            return image
        if h <= 0 or w <= 0 or width <= 0 or height <= 0:
            return image
        scale = min(width / w, height / h)
        fw = max(1, min(width, round(w * scale)))
        fh = max(1, min(height, round(h * scale)))
        resized = ResolutionSelectorPlusJosiaV2._resize_image(image, fw, fh)
        canvas = torch.zeros((image.shape[0], height, width, image.shape[3]),
                             dtype=image.dtype, device=image.device)
        x0 = (width - fw) // 2
        y0 = (height - fh) // 2
        canvas[:, y0:y0 + fh, x0:x0 + fw, :] = resized
        return canvas

    @staticmethod
    def _save_preview(image):
        """把输出 IMAGE 存成临时 PNG，供前端 executed → node.imgs → Josia 画布底图直连。"""
        import os
        import random
        import folder_paths
        import numpy as np
        from PIL import Image as PILImage

        temp_dir = folder_paths.get_temp_directory()
        subfolder = "resolution_selector_plus"
        out_dir = os.path.join(temp_dir, subfolder)
        os.makedirs(out_dir, exist_ok=True)
        tag = "".join(random.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(12))
        results = []
        for idx, img_t in enumerate(image):
            arr = np.clip(255.0 * img_t.detach().cpu().numpy(), 0, 255).astype(np.uint8)
            name = f"rsp_{tag}_{idx}.png"
            PILImage.fromarray(arr).save(os.path.join(out_dir, name), compress_level=1)
            results.append({"filename": name, "subfolder": subfolder, "type": "temp"})
        return results

    def run(self, 宽高比=DEFAULT_ASPECT, 百万像素=1.0, 对齐倍数=DEFAULT_MULTIPLE,
            比例模式=DEFAULT_MODE, 适配方式=DEFAULT_FIT, 图像=None,
            裁切方向=DEFAULT_CROP_DIR, 裁切水平位置=0.0, 裁切垂直位置=0.0):
        import math
        aspect = str(宽高比)
        mp = float(百万像素)
        mult = int(str(对齐倍数))
        # 兼容旧工作流/浏览器缓存里的 v1.5~1.8 模式名
        mode = {
            "自动(读图片精确比例)": MODE_FREE,
            "近似(约束到8档)": MODE_MANUAL,
        }.get(str(比例模式), str(比例模式))
        out_image = None
        if 图像 is not None:
            try:
                w0, h0 = int(图像.shape[2]), int(图像.shape[1])
            except Exception:
                w0, h0 = None, None
            has_src = bool(w0 and h0 and w0 > 0 and h0 > 0)
            matched = self._aspect_from_image(图像) if has_src else None
            if mode == MODE_FREE:
                # 自由：按图片精确 W/H 算尺寸；输出最接近的合法档位仅用于 Josia combo 连线
                if matched is not None:
                    aspect = matched
                wr, hr = (w0, h0) if has_src else ASPECT_TABLE.get(aspect, ASPECT_TABLE[DEFAULT_ASPECT])
            elif mode == MODE_NEAREST:
                # 近似约束：按图片比例匹配 8 档中最近一档，用该档比例算目标尺寸
                if matched is not None:
                    aspect = matched
                wr, hr = ASPECT_TABLE.get(aspect, ASPECT_TABLE[DEFAULT_ASPECT])
            else:
                # 使用宽高比：完全按手选档位（1:1 + 1MP ⇒ 1024×1024）；
                # 手选「自定义」时没有额外宽高来源，退回源图精确比例。
                if str(宽高比) == "自定义" and has_src:
                    wr, hr = w0, h0
                else:
                    wr, hr = ASPECT_TABLE.get(aspect, ASPECT_TABLE[DEFAULT_ASPECT])
            scale = math.sqrt(mp * 1024 * 1024 / (wr * hr))
            width = max(mult, round(wr * scale / mult) * mult)
            height = max(mult, round(hr * scale / mult) * mult)
            # 目标比例与源图不一致时，按所选适配方式处理
            fit = str(适配方式)
            if fit == FIT_CHOICES[1]:      # 裁剪（方向可选）
                direction = str(裁切方向)
                # 兼容旧缓存里残留的两个滑块值
                if direction == DEFAULT_CROP_DIR:
                    if float(裁切水平位置 or 0) <= -0.5:
                        direction = "靠左"
                    elif float(裁切水平位置 or 0) >= 0.5:
                        direction = "靠右"
                    elif float(裁切垂直位置 or 0) <= -0.5:
                        direction = "靠上"
                    elif float(裁切垂直位置 or 0) >= 0.5:
                        direction = "靠下"
                src = self._center_crop(图像, width, height, direction)
                out_image = self._resize_image(src, width, height)
            elif fit == FIT_CHOICES[2]:    # 等比缩放留黑边
                out_image = self._contain_pad(图像, width, height)
            else:                          # 拉伸填满（默认，同 1.5）
                out_image = self._resize_image(图像, width, height)
        else:
            wr, hr = ASPECT_TABLE.get(aspect, ASPECT_TABLE[DEFAULT_ASPECT])
            scale = math.sqrt(mp * 1024 * 1024 / (wr * hr))
            width = round(wr * scale / mult) * mult
            height = round(hr * scale / mult) * mult
        result = (out_image, width, height, aspect, float(mp), str(对齐倍数))
        if out_image is not None:
            try:
                ui_images = self._save_preview(out_image)
                if ui_images:
                    # ui.dims 供前端广播 _jencOutSize，Josia 画布坐标基准直接对齐缩放后的实际尺寸
                    return {"ui": {"images": ui_images, "dims": [width, height]}, "result": result}
            except Exception as e:
                print(f"[ResolutionSelectorPlusJosiaV2] 预览生成失败: {e}")
        return result


NODE_CLASS_MAPPINGS = {
    "ResolutionSelectorPlusV2": ResolutionSelectorPlusJosiaV2,
    # 旧 ID 保留为别名，兼容已保存的工作流
    "ResolutionSelectorPlusJosiaV2": ResolutionSelectorPlusJosiaV2,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "ResolutionSelectorPlusV2": "分辨率选择器+",
    "ResolutionSelectorPlusJosiaV2": "分辨率选择器+ (旧ID)",
}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
