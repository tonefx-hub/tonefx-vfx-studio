"""The chain editor's block icons (fw_free_chain/chain_screen.c): the app's own small block images, the ones its stomp mode and
chain-move screen use.

V1.1.1 has one image per menu and state (12 menus x bypassed / on; lv_img_dsc_t, RGB565 + alpha, 48x59 or 48x60). The
chain editor points at them by address (`header()` writes the table `screens.build` includes); nothing is embedded or
patched. The block of a slot shows the image of the menu its effect came from (its type).
"""
import os

GP_SLOTS = ['PRE', 'WAH', 'DST', 'NS', 'AMP', 'NR', 'CAB', 'EQ', 'MOD', 'DLY', 'RVB', 'VOL']
W, H = 48, 60
# the app's block image of each slot (library.MENUS order): (bypassed, on)
FACTORY = [
    (0x8018a534, 0x8018c700), (0x8019b1e4, 0x8019d320), (0x801796d4, 0x8017b8a0), (0x80192c64, 0x80194e30),
    (0x8016cdbc, 0x8016eef8), (0x8018619c, 0x80188368), (0x80171034, 0x80173170), (0x8017da6c, 0x8017fc38),
    (0x80181e04, 0x80183fd0), (0x8017533c, 0x80177508), (0x8018e8cc, 0x80190a98), (0x80196f6c, 0x801990a8),
]
ARROW = 0x800dc360                      # the app's white up arrow, 30x20 (under the selected block)


# ---- block images of our own (the app's NS pedal, repainted with another colour and label: the NAM block) ----------------------------------------
VFX_HUE = 46 / 360.0                    # the default body colour: gold (the other blocks are magenta, teal, red, violet, orange, white, beige, cyan, pink, blue, green)


def _decode(app, addr):
    """the app's lv_img_dsc_t at `addr` (RGB565 + alpha, 3 bytes a pixel) -> a PIL RGBA image"""
    import struct
    from PIL import Image
    h = struct.unpack('<III', app.read(addr, 12))
    w, hh = (h[0] >> 10) & 0x7ff, (h[0] >> 21) & 0x7ff
    d = app.read(h[2], h[1])
    im = Image.new('RGBA', (w, hh))
    px = im.load()
    for i in range(w * hh):
        v = d[3 * i] | d[3 * i + 1] << 8
        px[i % w, i // w] = (((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31, d[3 * i + 2])
    return im


def _bold_font():
    import glob
    for p in ('/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        if os.path.exists(p):
            return p
    hit = glob.glob('/usr/share/fonts/**/*Sans*Bold*.ttf', recursive=True)
    if not hit:
        raise FileNotFoundError('no bold sans TTF for the VFX label (install fonts-liberation)')
    return hit[0]


def vfx_image(app, on, text='VFX', hue=None):
    """the NS block's pedal with the body in gold and its label ("N->S") repainted as `text` -> PIL RGBA, 48x59"""
    import colorsys
    from collections import Counter
    from PIL import Image, ImageDraw, ImageFont
    im = _decode(app, FACTORY[3][1 if on else 0])
    W, H = im.size
    px = im.load()
    cnt = Counter(px[x, y][:3] for y in range(H) for x in range(W) if px[x, y][3] > 200)
    fill = cnt.most_common(1)[0][0]
    textc = (255, 255, 255) if on else (123, 125, 131)
    near = lambda c: sum((a - b) ** 2 for a, b in zip(c[:3], textc)) < 50 * 50
    lab = [(x, y) for y in range(42, 57) for x in range(5, W - 5) if px[x, y][3] > 200 and near(px[x, y])]
    x0, x1, y0, y1 = min(x for x, _ in lab), max(x for x, _ in lab), min(y for _, y in lab), max(y for _, y in lab)
    for y in range(y0 - 1, y1 + 2):                                   # clear the old label (to the body colour)
        for x in range(x0 - 1, x1 + 2):
            if px[x, y][3] > 150:
                px[x, y] = fill + (px[x, y][3],)
    big = ImageFont.truetype(_bold_font(), 200)
    tmp = Image.new('L', (1600, 400), 0)
    ImageDraw.Draw(tmp).text((20, 20), text, font=big, fill=255)
    g = tmp.crop(tmp.getbbox())
    th = y1 - y0 + 1
    s = th / g.size[1]
    mask = g.resize((max(1, round(g.size[0] * s)), th), Image.LANCZOS)
    layer = Image.new('RGBA', mask.size, textc + (0,))
    layer.putalpha(mask)
    im.alpha_composite(layer, ((x0 + x1) // 2 - mask.size[0] // 2, y0))
    px = im.load()
    for y in range(H):                                                # the body hue: the coloured pixels (not the white knobs / text) move to gold
        for x in range(W):
            r, g_, b, a = px[x, y]
            hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g_ / 255, b / 255)
            if a and ss > 0.25 and on:
                r, g_, b = (int(c * 255) for c in colorsys.hsv_to_rgb(VFX_HUE if hue is None else hue, min(1.0, ss * 0.95), min(1.0, vv * 1.0)))
                px[x, y] = (r, g_, b, a)
    return im


NAM_HUE = 205 / 360.0                    # the NAM (A2 Lite) block: blue, like the factory NAM tile


def vfx_bytes(app, on, text='VFX', hue=None):
    """vfx_image() as the lv_img_dsc_t data: RGB565 (little endian) + alpha, 3 bytes a pixel"""
    im = vfx_image(app, on, text, hue)
    out = bytearray()
    for r, g, b, a in im.getdata():
        v = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
        out += bytes((v & 0xff, v >> 8, a))
    return bytes(out), im.size


def header(out, app=None):
    """<out>/icons.h for the screen: the images' addresses per slot (0 bypassed / 1 on) and the arrow; with `app`, the NAM block's own
    two images too (gp_nam_icon[0 bypassed / 1 on], embedded in the screen)"""
    lines = ['/* generated by core/icons.py: the app\'s own block images */', '#pragma once',
             '#define GP_ICON_W %d' % W, '#define GP_ICON_H %d' % H, '#define GP_ARROW ((const void *)%#x)' % ARROW,
             'static const void *const gp_icon[12][2] = {']
    for slot, (off, on) in zip(GP_SLOTS, FACTORY):
        lines.append('    {(const void *)%#x, (const void *)%#x},   /* %s */' % (off, on, slot))
    lines.append('};')
    if app is not None:
        w = h = 0
        lines.append('typedef struct { unsigned int header, data_size; const unsigned char *data; } gp_vfx_dsc_t;   /* lv_img_dsc_t: cf 5 = true colour + alpha */')
        for st in (0, 1):                                                  # the NAM block's own images
            data, (w, h) = vfx_bytes(app, st == 1, 'NAM', NAM_HUE)
            lines.append('static const unsigned char gp_nam_px%d[%d] = {%s};' % (st, len(data), ','.join(str(b) for b in data)))
        lines.append('static const gp_vfx_dsc_t gp_nam_icon[2] = {')
        for st in (0, 1):
            lines.append('    {5u | (%du << 10) | (%du << 21), sizeof gp_nam_px%d, gp_nam_px%d},' % (w, h, st, st))
        lines.append('};')
    path = os.path.join(out, 'icons.h')
    with open(path, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    return path
