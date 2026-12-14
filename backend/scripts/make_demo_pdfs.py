"""Generate demo answer-sheet PDFs (typed + a synthetic 'scanned' page) into demo_data/ and frontend/public/demo/.

Run from backend/:  python -m scripts.make_demo_pdfs
The scanned sample is rendered text on ruled paper (NOT real handwriting); it exercises line segmentation and OCR.
"""
import random
import shutil
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "demo_data"
PUBLIC = ROOT / "frontend" / "public" / "demo"

SHEETS = {
    "english_good_answers.pdf": [
        ("What is Papa searching for? (1 mark)", "Papa is searching for his spectacles. He has lost them."),
        ("Describe the places where Papa looked for his spectacles. (3 marks)", "Papa looked inside his pockets, under his chair and near the window."),
        ("At last, where does Papa find his lost item? (2 marks)", "At last Papa finds his spectacles on his head."),
    ],
    "english_weak_answers.pdf": [
        ("What is Papa searching for? (1 mark)", "Papa is searching for his goat in the garden."),
        ("Describe the places where Papa looked for his spectacles. (3 marks)", "I like cricket."),
        ("At last, where does Papa find his lost item? (2 marks)", "Papa finds it in the kitchen."),
    ],
    "evs_super_senses.pdf": [
        ("How do dogs use their sense of smell? (2 marks)", "Dogs have a very strong sense of smell. They use it to find food and to know about things around them."),
    ],
    "maths_arithmetic.pdf": [
        ("What is 20 / 4? (2 marks)", "20 / 4 = 5"),
        ("What is 12 x 3? (2 marks)", "12 x 3 = 35"),
    ],
}


def write_typed(path: Path, pairs):
    document = pymupdf.open()
    page = document.new_page()
    y = 90
    page.insert_text((60, 60), "Student Notebook - Answer Sheet", fontsize=15)
    for index, (question, answer) in enumerate(pairs, start=1):
        page.insert_textbox(pymupdf.Rect(60, y, 540, y + 40), f"Q{index}: {question}", fontsize=12)
        page.insert_textbox(pymupdf.Rect(60, y + 42, 540, y + 120), f"Answer: {answer}", fontsize=12)
        y += 130
    document.save(path)
    document.close()


def write_scanned(path: Path, pairs, seed=7):
    rng = random.Random(seed)
    width, height = 1240, 1754  # A4 @150 dpi
    image = Image.new("L", (width, height), 244)
    draw = ImageDraw.Draw(image)
    for y in range(150, height - 80, 62):  # ruled lines
        draw.line([(40, y), (width - 40, y)], fill=170, width=2)
    draw.line([(120, 0), (120, height)], fill=150, width=2)  # margin
    font_path = next(
        (p for p in ["/usr/share/fonts/truetype/google-fonts/ofl/comicrelief/ComicRelief-Regular.ttf",
                     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/comic.ttf", "C:/Windows/Fonts/arial.ttf"]
         if Path(p).exists()),
        None,
    )
    font = ImageFont.truetype(font_path, 38) if font_path else ImageFont.load_default()
    line_y = 150
    for index, (question, answer) in enumerate(pairs, start=1):
        for text in (f"Q{index}: {question}", f"Answer: {answer}"):
            words, current = text.split(), ""
            for word in words:
                trial = f"{current} {word}".strip()
                if draw.textlength(trial, font=font) > width - 240:
                    draw.text((140 + rng.randint(-3, 3), line_y - 46 + rng.randint(-2, 2)), current, fill=40, font=font)
                    line_y += 62
                    current = word
                else:
                    current = trial
            draw.text((140 + rng.randint(-3, 3), line_y - 46 + rng.randint(-2, 2)), current, fill=40, font=font)
            line_y += 62
        line_y += 30
    array = np.asarray(image, dtype=np.float32) + np.random.default_rng(seed).normal(0, 4, (height, width))
    image = Image.fromarray(np.clip(array, 0, 255).astype("uint8")).rotate(0.6, fillcolor=244)
    temp = path.with_suffix(".png")
    image.convert("RGB").save(temp)
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_image(page.rect, filename=str(temp))
    document.save(path)
    document.close()
    temp.unlink()


def main():
    OUT.mkdir(exist_ok=True)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for name, pairs in SHEETS.items():
        write_typed(OUT / name, pairs)
    write_scanned(OUT / "scanned_evs_sample.pdf", [SHEETS["evs_super_senses.pdf"][0]] + [("Why are mangoes available round the year? (3 marks)", "We make pickles and jam from mangoes so we can eat mangoes round the year.")])
    for pdf in OUT.glob("*.pdf"):
        shutil.copy(pdf, PUBLIC / pdf.name)
    print("Created:", ", ".join(sorted(p.name for p in OUT.glob("*.pdf"))))


if __name__ == "__main__":
    main()
