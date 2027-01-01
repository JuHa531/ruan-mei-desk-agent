"""
把方形头像做成圆形徽章图标：人物居中裁切 + 圆形遮罩 + 青玉渐变外环 + 淡金内环 + 透明底。

用法（在仓库根目录）：
    python scripts/make_round_icon.py            # 默认读 app/assets/icon-source.png
    python scripts/make_round_icon.py 某图.png    # 指定原图

生成：
    app/assets/icon.png      512  侧栏头像 / 浏览器标签页
    app/assets/icon-192.png  192  浏览器「安装成应用」
    app/assets/icon.ico      多尺寸，桌面快捷方式
    app/assets/window.ico    多尺寸，桌面窗口 / 任务栏
第一次运行会把原来的方形 icon.png 备份成 icon-source.png，以后都从它重新生成，不会越裁越小。
"""
import os
import shutil
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "app", "assets")
SOURCE = os.path.join(ASSETS, "icon-source.png")

# 裁切框（相对原图边长的比例）：中心点和边长。默认对准脸和手里的杯子。
CENTER = (0.54, 0.53)
SIDE = 0.92

S = 2048          # 超采样画布，最后缩小得到平滑边缘
JADE_A = (159, 240, 218)
JADE_B = (47, 160, 136)
GOLD = (220, 198, 144)


def radial_ring(size, inner, outer):
    """青玉渐变圆环（左上亮、右下深）。"""
    big = Image.linear_gradient("L").resize((size * 2, size * 2)).rotate(-45, resample=Image.BICUBIC)
    grad = big.crop((size // 2, size // 2, size // 2 + size, size // 2 + size))   # 只取中间，避开旋转后的空角
    ring = Image.composite(Image.new("RGB", (size, size), JADE_B),
                           Image.new("RGB", (size, size), JADE_A), grad)
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((size / 2 - outer, size / 2 - outer, size / 2 + outer, size / 2 + outer), fill=255)
    d.ellipse((size / 2 - inner, size / 2 - inner, size / 2 + inner, size / 2 + inner), fill=0)
    out = ring.convert("RGBA")
    out.putalpha(mask)
    return out


def build(src_path):
    src = Image.open(src_path).convert("RGB")
    w, h = src.size
    side = int(min(w, h) * SIDE)
    cx, cy = int(w * CENTER[0]), int(h * CENTER[1])
    left = max(0, min(w - side, cx - side // 2))
    top = max(0, min(h - side, cy - side // 2))
    face = src.crop((left, top, left + side, top + side))

    c = S / 2
    r_outer = S * 0.480          # 外环外沿
    r_ring = S * 0.458           # 外环内沿 = 头像外沿
    r_gold = S * 0.452           # 细金线

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 柔和投影
    shadow = Image.new("L", (S, S), 0)
    ImageDraw.Draw(shadow).ellipse((c - r_outer, c - r_outer + S * 0.012,
                                    c + r_outer, c + r_outer + S * 0.012), fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(S * 0.012))
    canvas.paste((2, 10, 8, 255), (0, 0), shadow)

    # 头像本体（略微提一点饱和、压一点暗角）
    d = int(r_ring * 2)
    pic = face.resize((d, d), Image.LANCZOS).convert("RGBA")
    vign = Image.radial_gradient("L").resize((d, d))           # 中心 0 → 边缘 255
    dark = Image.new("RGBA", (d, d), (4, 18, 14, 0))
    dark.putalpha(vign.point(lambda v: int(max(0, v - 150) * 0.9)))
    pic = Image.alpha_composite(pic, dark)
    m = Image.new("L", (d, d), 0)
    ImageDraw.Draw(m).ellipse((0, 0, d - 1, d - 1), fill=255)
    canvas.paste(pic, (int(c - r_ring), int(c - r_ring)), m)

    # 青玉外环 + 金色细线
    canvas = Image.alpha_composite(canvas, radial_ring(S, r_ring, r_outer))
    gl = ImageDraw.Draw(canvas)
    w_gold = max(2, int(S * 0.006))
    gl.ellipse((c - r_gold, c - r_gold, c + r_gold, c + r_gold), outline=GOLD + (230,), width=w_gold)
    # 外环高光（上沿一道浅亮弧）
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(hl).arc((c - r_outer + S * 0.008, c - r_outer + S * 0.008,
                            c + r_outer - S * 0.008, c + r_outer - S * 0.008),
                           start=200, end=320, fill=(255, 255, 255, 120), width=int(S * 0.008))
    canvas = Image.alpha_composite(canvas, hl.filter(ImageFilter.GaussianBlur(S * 0.003)))
    return canvas


def crop_face(src_path):
    src = Image.open(src_path).convert("RGB")
    w, h = src.size
    side = int(min(w, h) * SIDE)
    cx, cy = int(w * CENTER[0]), int(h * CENTER[1])
    left = max(0, min(w - side, cx - side // 2))
    top = max(0, min(h - side, cy - side // 2))
    return src.crop((left, top, left + side, top + side))


def rr_mask(size, box, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle(box, radius=radius, fill=255)
    return m


def build_squircle(src_path):
    """Windows 11 风格的圆角方形应用图标：满幅人物 + 细描边 + 底部微暗 + 投影。"""
    face = crop_face(src_path)
    pad = S * 0.035                       # 留给投影的边距
    box = (pad, pad, S - pad, S - pad)
    side = int(S - pad * 2)
    radius = side * 0.23

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow = rr_mask(S, (pad, pad + S * 0.012, S - pad, S - pad + S * 0.012), radius)
    shadow = shadow.point(lambda v: v * 120 // 255).filter(ImageFilter.GaussianBlur(S * 0.014))
    canvas.paste((2, 10, 8, 255), (0, 0), shadow)

    pic = face.resize((side, side), Image.LANCZOS).convert("RGBA")
    # 底部一层青墨渐变，压住杂乱的背景，也让小尺寸更有层次
    fade = Image.linear_gradient("L").resize((side, side)).point(lambda v: int(max(0, v - 140) * 1.1))
    tint = Image.new("RGBA", (side, side), (6, 30, 24, 0))
    tint.putalpha(fade)
    pic = Image.alpha_composite(pic, tint)
    canvas.paste(pic, (int(pad), int(pad)), rr_mask(side, (0, 0, side - 1, side - 1), radius))

    # 青玉渐变描边 + 内侧一道淡金细线 + 顶部高光
    stroke = max(4, int(S * 0.016))
    ring_mask = rr_mask(S, box, radius)
    inner = rr_mask(S, (pad + stroke, pad + stroke, S - pad - stroke, S - pad - stroke), radius - stroke)
    ring_mask = Image.composite(Image.new("L", (S, S), 0), ring_mask, inner)
    ring = radial_ring(S, 0, S)            # 复用渐变色
    ring.putalpha(ring_mask)
    canvas = Image.alpha_composite(canvas, ring)
    d = ImageDraw.Draw(canvas)
    g = stroke + max(2, int(S * 0.004))
    d.rounded_rectangle((pad + g, pad + g, S - pad - g, S - pad - g), radius=radius - g,
                        outline=GOLD + (200,), width=max(2, int(S * 0.005)))
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hm = rr_mask(S, box, radius)
    top_fade = Image.linear_gradient("L").resize((S, S)).point(lambda v: max(0, 70 - v))
    hl.putalpha(Image.composite(top_fade, Image.new("L", (S, S), 0), hm))
    hl = Image.merge("RGBA", (*Image.new("RGB", (S, S), (255, 255, 255)).split(), hl.split()[3]))
    return Image.alpha_composite(canvas, hl)


def save_ico(img, path):
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    img.resize((256, 256), Image.LANCZOS).save(path, sizes=sizes)


def main():
    os.makedirs(ASSETS, exist_ok=True)
    src = sys.argv[1] if len(sys.argv) > 1 else SOURCE
    if src == SOURCE and not os.path.isfile(SOURCE):
        shutil.copy2(os.path.join(ASSETS, "icon.png"), SOURCE)
        print("已备份原图 -> app/assets/icon-source.png")

    # 圆形：应用里左上角的侧栏头像 + 浏览器标签页
    build(src).resize((512, 512), Image.LANCZOS).save(os.path.join(ASSETS, "icon.png"))

    # 圆角方形：桌面快捷方式 / 任务栏 / 窗口 / 安装成应用 / 桌宠
    sq = build_squircle(src)
    sq.resize((192, 192), Image.LANCZOS).save(os.path.join(ASSETS, "icon-192.png"))
    sq.resize((512, 512), Image.LANCZOS).save(os.path.join(ASSETS, "app-icon.png"))
    # meimei-app.ico 是桌面/开机启动快捷方式指向的文件（换了新文件名，绕开 Windows 图标缓存）
    for name in ("icon.ico", "window.ico", "meimei-app.ico"):
        save_ico(sq, os.path.join(ASSETS, name))
    pet_ui = os.path.join(ROOT, "desktop-pet", "assets", "ui")
    if os.path.isdir(pet_ui):
        sq.resize((512, 512), Image.LANCZOS).save(os.path.join(pet_ui, "tray-icon.png"))
        save_ico(sq, os.path.join(pet_ui, "app-icon.ico"))
    print("已生成：icon.png（圆形头像）/ icon-192.png / app-icon.png / icon.ico / window.ico / 桌宠 tray-icon.png、app-icon.ico")


if __name__ == "__main__":
    main()
