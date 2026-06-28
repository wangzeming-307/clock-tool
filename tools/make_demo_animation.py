from __future__ import annotations

import math
from pathlib import Path

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "demo"
FRAME_DIR = OUT_DIR / "frames"
MP4_PATH = OUT_DIR / "clock_tool_demo.mp4"
GIF_PATH = OUT_DIR / "clock_tool_demo_preview.gif"

SCREENSHOTS = [
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-9e5bc390-ef97-4d83-ad19-5f825b9e6b5c.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-2eb2754f-8c73-4476-bf3f-58b16b697dea.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-0ac0013f-b286-44e3-bd2f-d4b142c35eb6.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-0b80c5bd-ed4a-4e68-a443-c57cabd17d6e.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-6779a502-8db9-4213-8d57-c1768d2030e8.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-2affa898-20b8-491e-80a2-f08871576c2c.png"),
    Path(r"C:\Users\ZM0DAB~1.Z\AppData\Local\Temp\codex-clipboard-70de36e0-b9c0-4d73-8cf2-d4d486c6f336.png"),
]

SCENES = [
    {
        "title": "Clock Tool: 新建项目",
        "caption": "启动软件后，左侧是时钟表，右侧是结构图和属性面板。",
        "highlight": [(0.00, 0.00, 1.00, 0.08)],
        "zoom": (1.00, 1.03),
    },
    {
        "title": "导入时钟表",
        "caption": "点击 Import，导入 CSV 或 Excel 时钟表。",
        "highlight": [(0.112, 0.021, 0.145, 0.041)],
        "zoom": (1.00, 1.04),
    },
    {
        "title": "选择输入文件",
        "caption": "选择 sample_clocks 或你自己的时钟表文件。",
        "highlight": [(0.017, 0.058, 0.603, 0.106)],
        "zoom": (1.02, 1.08),
    },
    {
        "title": "自动生成时钟结构",
        "caption": "导入后可使用 Fit / Auto Layout，让时钟依赖从左到右自动排布。",
        "highlight": [(0.525, 0.070, 0.840, 0.685), (0.293, 0.020, 0.327, 0.041)],
        "zoom": (1.00, 1.04),
    },
    {
        "title": "悬停查看频率",
        "caption": "鼠标悬停在虚线时钟模块上，显示 NOD / OD 频率。",
        "highlight": [(0.490, 0.495, 0.760, 0.612)],
        "zoom": (1.00, 1.06),
    },
    {
        "title": "编辑属性",
        "caption": "attribute 和 occ 支持下拉选择，也可以手动输入。",
        "highlight": [(0.795, 0.030, 0.910, 0.165)],
        "zoom": (1.00, 1.04),
    },
    {
        "title": "导出 PDF",
        "caption": "点击 Export PDF，输出可分享、可归档的时钟结构图。",
        "highlight": [(0.184, 0.020, 0.218, 0.039), (0.575, 0.090, 0.842, 0.700)],
        "zoom": (1.00, 1.04),
    },
]

W, H = 1920, 1080
FPS = 24
SCENE_SECONDS = 3.4
TRANSITION_SECONDS = 0.35


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


TITLE_FONT = font(42, True)
CAPTION_FONT = font(28)
STEP_FONT = font(22, True)


def rounded_rectangle(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], radius: int, **kwargs) -> None:
    draw.rounded_rectangle(box, radius=radius, **kwargs)


def ease(t: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * t)


def fit_image(image: Image.Image, scale_boost: float) -> tuple[Image.Image, tuple[int, int], float]:
    max_w, max_h = W - 140, H - 190
    scale = min(max_w / image.width, max_h / image.height) * scale_boost
    new_size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
    resized = image.resize(new_size, Image.Resampling.LANCZOS)
    x = (W - resized.width) // 2
    y = 118 + (max_h - resized.height) // 2
    return resized, (x, y), scale


def make_frame(image: Image.Image, scene: dict, frame_t: float, fade: float) -> Image.Image:
    z0, z1 = scene["zoom"]
    z = z0 + (z1 - z0) * ease(frame_t)
    shot, (sx, sy), scale = fit_image(image, z)

    bg = Image.new("RGB", (W, H), "#edf4ff")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W - 520, -260, W + 180, 420), fill=(56, 189, 248, 70))
    gd.ellipse((-260, H - 430, 480, H + 260), fill=(34, 197, 94, 45))
    bg = Image.alpha_composite(bg.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(30)))

    shadow = Image.new("RGBA", (shot.width + 32, shot.height + 32), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    rounded_rectangle(sd, (16, 16, shot.width + 16, shot.height + 16), 18, fill=(15, 23, 42, 62))
    bg.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)), (sx - 16, sy - 16))
    bg.alpha_composite(shot.convert("RGBA"), (sx, sy))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    rounded_rectangle(draw, (54, 30, W - 54, 102), 22, fill=(255, 255, 255, 218), outline=(191, 219, 254, 255), width=2)
    draw.text((82, 48), scene["title"], font=TITLE_FONT, fill="#0f172a")
    step = f"STEP {SCENES.index(scene) + 1:02d}"
    step_w = draw.textlength(step, font=STEP_FONT)
    rounded_rectangle(draw, (W - 205, 47, W - 82, 86), 18, fill=(37, 99, 235, 230))
    draw.text((W - 143 - step_w / 2, 56), step, font=STEP_FONT, fill="white")

    caption_box = (90, H - 120, W - 90, H - 48)
    rounded_rectangle(draw, caption_box, 22, fill=(15, 23, 42, 220))
    draw.text((126, H - 99), scene["caption"], font=CAPTION_FONT, fill="white")

    for rect in scene["highlight"]:
        x1, y1, x2, y2 = rect
        hx1 = sx + x1 * shot.width
        hy1 = sy + y1 * shot.height
        hx2 = sx + x2 * shot.width
        hy2 = sy + y2 * shot.height
        pulse = 0.5 + 0.5 * math.sin(frame_t * math.pi * 4)
        width = int(5 + pulse * 3)
        rounded_rectangle(
            draw,
            (int(hx1) - 8, int(hy1) - 8, int(hx2) + 8, int(hy2) + 8),
            10,
            outline=(37, 99, 235, 255),
            width=width,
        )
        rounded_rectangle(
            draw,
            (int(hx1) - 8, int(hy1) - 8, int(hx2) + 8, int(hy2) + 8),
            10,
            fill=(59, 130, 246, 28),
        )

    bg = Image.alpha_composite(bg, overlay)
    if fade < 1:
        fade_layer = Image.new("RGBA", (W, H), (237, 244, 255, int((1 - fade) * 255)))
        bg = Image.alpha_composite(bg, fade_layer)
    return bg.convert("RGB")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FRAME_DIR.mkdir(parents=True, exist_ok=True)
    images = [Image.open(path).convert("RGB") for path in SCREENSHOTS]
    scene_frames = int(SCENE_SECONDS * FPS)
    transition_frames = int(TRANSITION_SECONDS * FPS)

    writer = imageio.get_writer(MP4_PATH, fps=FPS, codec="libx264", quality=8, macro_block_size=1)
    gif_frames = []
    frame_index = 0
    for scene_index, (image, scene) in enumerate(zip(images, SCENES)):
        for i in range(scene_frames):
            t = i / max(1, scene_frames - 1)
            fade_in = min(1.0, i / max(1, transition_frames)) if scene_index == 0 else 1.0
            frame = make_frame(image, scene, t, fade_in)
            writer.append_data(np.asarray(frame))
            if frame_index % 3 == 0:
                gif_frames.append(frame.resize((960, 540), Image.Resampling.LANCZOS))
            if frame_index % FPS == 0:
                frame.save(FRAME_DIR / f"frame_{frame_index:04d}.png")
            frame_index += 1
    writer.close()
    imageio.mimsave(GIF_PATH, gif_frames, fps=8, loop=0)
    print(MP4_PATH)
    print(GIF_PATH)
    print(FRAME_DIR)


if __name__ == "__main__":
    main()
