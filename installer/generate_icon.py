from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).parent
image = Image.new("RGBA", (256, 256))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((4, 4, 252, 252), radius=57, fill="#14263A", outline="#344C63", width=5)
draw.ellipse((59, 59, 197, 197), outline="#84E4C3", width=11)
draw.ellipse((108, 108, 148, 148), fill="#84E4C3")
for line in [(128, 37, 128, 75), (128, 181, 128, 219), (37, 128, 75, 128), (181, 128, 219, 128)]:
    draw.line(line, fill="#84E4C3", width=10)
image.save(root / "pisko.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
