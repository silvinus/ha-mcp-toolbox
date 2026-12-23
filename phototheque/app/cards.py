"""Pictures drawn for the TV, which can only show images: the quiz, and one person through the years."""
import io

from PIL import Image, ImageDraw, ImageFilter, ImageFont

WIDE, HIGH = 1920, 1080
BACK, TEXT, DIM, ACCENT, GOOD = (20, 23, 28), (232, 235, 240), (154, 164, 178), (110, 168, 255), (39, 196, 139)
LETTERS = "ABCD"


def font(size, bold=False):
    for name in (("DejaVuSans-Bold.ttf", "arialbd.ttf") if bold else ("DejaVuSans.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def crop(file, x, y, size, side=1000):
    """A square around a face, always at the same scale. `x`, `y`: centre, `size`: width of the face, in shares of the picture."""
    with Image.open(file) as image:
        image = image.convert("RGB")
    w, h = image.size
    half = min(max(size * w * 1.5, 40), min(w, h) / 2)
    left, top = min(max(x * w - half, 0), w - 2 * half), min(max(y * h - half * 0.9, 0), h - 2 * half)
    return image.resize((side, side), Image.LANCZOS, (left, top, left + 2 * half, top + 2 * half))


def jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


def _fit(draw, text, width, size, bold=False):
    while size > 24 and draw.textlength(text, font(size, bold)) > width:
        size -= 4
    return font(size, bold)


def _lines(draw, text, width, letters):
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if draw.textlength(longer, letters) <= width or not lines[-1]:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def _blurred(picture):
    """The picture itself, dark and out of focus, behind the sharp one."""
    scale = max(WIDE / picture.width, HIGH / picture.height) / 8
    small = picture.resize((round(picture.width * scale) + 1, round(picture.height * scale) + 1)).filter(ImageFilter.GaussianBlur(6))
    left, top = (small.width - WIDE // 8) // 2, (small.height - HIGH // 8) // 2
    small = small.crop((left, top, left + WIDE // 8, top + HIGH // 8)).resize((WIDE, HIGH), Image.BICUBIC)
    return Image.blend(small, Image.new("RGB", small.size, BACK), 0.6)


def title(big, small=""):
    image = Image.new("RGB", (WIDE, HIGH), BACK)
    draw = ImageDraw.Draw(image)
    draw.text((WIDE / 2, HIGH / 2 - 40), big, TEXT, _fit(draw, big, WIDE - 200, 130, True), anchor="mm")
    draw.text((WIDE / 2, HIGH / 2 + 90), small, DIM, _fit(draw, small, WIDE - 200, 56), anchor="mm")
    return jpeg(image)


def year(face, when, text):
    """One year of a person: the face on the left, the year and the age on the right."""
    image = _blurred(face)
    image.paste(face.resize((960, 960)), (60, 60))
    draw = ImageDraw.Draw(image)
    draw.text((1500, 470), str(when), TEXT, font(190, True), anchor="mm")
    draw.text((1500, 640), text, ACCENT, _fit(draw, text, 760, 80), anchor="mm")
    return jpeg(image)


def question(picture, number, total, text, options, answer=None, more=""):
    """A question with its four answers. With `answer`, the right one is lit."""
    image, shown = _blurred(picture), picture.copy()
    shown.thumbnail((1180, 960), Image.LANCZOS)
    if max(shown.width / 1180, shown.height / 960) < 0.99:
        scale = min(1180 / shown.width, 960 / shown.height)
        shown = shown.resize((round(shown.width * scale), round(shown.height * scale)), Image.LANCZOS)
    image.paste(shown, (40 + (1180 - shown.width) // 2, 60 + (960 - shown.height) // 2))
    draw = ImageDraw.Draw(image)
    draw.text((1270, 70), f"Question {number} sur {total}", DIM, font(36))
    letters = font(58, True)
    for n, line in enumerate(_lines(draw, text, 600, letters)):
        draw.text((1270, 130 + 70 * n), line, TEXT, letters)
    for n, option in enumerate(options):
        top, good = 400 + 130 * n, n == answer
        draw.rounded_rectangle((1270, top, 1880, top + 108), 20, GOOD if good else (30, 35, 43), None if good else (46, 53, 64), 2)
        ink = BACK if good else TEXT if answer is None else DIM
        draw.text((1300, top + 54), LETTERS[n], ink if good else ACCENT if answer is None else DIM, font(46, True), anchor="lm")
        draw.text((1370, top + 54), option, ink, _fit(draw, option, 490, 46), anchor="lm")
    if more:
        draw.text((1270, 960), more, TEXT, _fit(draw, more, 610, 36))
    return jpeg(image)
