"""Перестановка блоків зображення. Для запуску достатньо відкрити blocks.py."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageOps
except ImportError:
    if __name__ == "__main__":
        import tkinter as tk
        from tkinter import messagebox
        tk.Tk().withdraw()
        messagebox.showerror("Потрібна бібліотека Pillow",
                             "У терміналі виконайте команду\npython -m pip install Pillow")
        sys.exit(1)
    raise


# 1. Формуємо послідовність позицій за початковим станом регістра LFSR.
def permutation(n, seed):
    if not 1 <= seed <= 0xFFFFFFFF:
        raise ValueError("Ключ має бути цілим числом від 1 до 4294967295.")
    order = list(range(n))
    state = seed
    for i in range(n - 1, 0, -1):
        for _ in range(32):
            bit = state & 1
            state >>= 1
            if bit:
                state ^= 0x80200003
        # Перестановка Фішера — Єйтса.
        j = state % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order


# 2. Для відновлення міняємо місцями джерело та призначення кожного блока.
def rearrange(image, block, seed, reverse=False):
    cols = image.width // block
    rows = image.height // block
    order = permutation(cols * rows, seed)
    result = Image.new("RGBA", image.size)
    for i, j in enumerate(order):
        if reverse:
            i, j = j, i
        x, y = (i % cols) * block, (i // cols) * block
        tile = image.crop((x, y, x + block, y + block))
        result.paste(tile, ((j % cols) * block, (j // cols) * block))
    return result


def encrypt(image, block, seed):
    if not 1 <= block < max(image.size):
        raise ValueError("Оберіть блок менший за довшу сторону фото.")
    # Доповнюємо тільки правий і нижній краї. Пікселі фото не обрізаємо.
    w, h = image.size
    padded = Image.new("RGBA", (w + (-w % block), h + (-h % block)))
    padded.paste(image, (0, 0))
    return rearrange(padded, block, seed)


def decrypt(image, key):
    w, h = key["original"]
    block = key["size"]
    if (block < 1 or min(w, h) < 1
            or image.size != (w + (-w % block), h + (-h % block))):
        raise ValueError("Розміри кадру не відповідають файлу ключа.")
    restored = rearrange(image, block, key["seed"], reverse=True)
    return restored.crop((0, 0, w, h))


# 3. Кожен запуск має окрему папку. Попередні файли залишаються на місці.
def new_folder(base):
    base = Path(base)
    if base.name in ("", ".."):
        base = base / "result"
    for number in count(1):
        folder = base if number == 1 else base.with_name(f"{base.name}_{number}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue


def read_photo(path):
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGBA")


def process(path, block=32, seed=2021, output=None):
    path = Path(path).resolve()
    original = read_photo(path)
    key = {"size": block, "seed": seed, "original": original.size}
    encrypted = encrypt(original, block, seed)
    restored = decrypt(encrypted, key)

    # Перевіряємо всі канали, зокрема прозорість.
    difference = ImageChops.difference(original, restored)
    if any(high for low, high in difference.getextrema()):
        raise ValueError("Відновлене зображення відрізняється від оригіналу.")
    del difference

    folder = new_folder(output or path.parent / "result")
    encrypted.save(folder / "encrypted.png")
    restored.save(folder / "restored.png")
    (folder / "key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    return folder, (original, encrypted, restored)


def open_folder(folder):
    if sys.platform == "win32":
        os.startfile(str(folder))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])


# 4. Графічне вікно. Обчислення виконуємо окремо, щоб вікно не зависало.
def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from PIL import ImageTk

    root = tk.Tk()
    root.title("Перестановка фрагментів зображення • LFSR")
    bg, ink, muted = "#f1f5f9", "#14263c", "#425775"
    root.configure(bg=bg)
    width = min(1080, root.winfo_screenwidth() - 64)
    height = min(630, root.winfo_screenheight() - 100)
    root.geometry(f"{width}x{height}")
    root.minsize(min(width, 780), min(height, 430))
    root.option_add("*Font", "{Segoe UI} 10")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(2, weight=1)
    photo = None
    folder = None
    worker = ThreadPoolExecutor(max_workers=1)

    def choose():
        nonlocal photo
        name = filedialog.askopenfilename(
            title="Виберіть зображення",
            filetypes=[("Зображення", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"),
                       ("Усі файли", "*.*")])
        if name:
            photo = Path(name)
            run()

    def run():
        try:
            seed = int(seed_box.get())
            block = int(block_box.get())
        except ValueError:
            messagebox.showwarning("Параметри", "Введіть цілий числовий ключ і розмір блока.")
            return
        if not photo:
            choose()
            return
        for button in (pick, apply, show):
            button.configure(state="disabled")
        status.configure(text=f"Обробка фото «{photo.name}»…")
        task = worker.submit(process, photo, block, seed)
        root.after(50, finish, task, block)

    def finish(task, block):
        nonlocal folder
        if not task.done():
            root.after(50, finish, task, block)
            return
        pick.configure(state="normal")
        apply.configure(state="normal")
        try:
            folder, images = task.result()
            w, h = images[0].size
            n = (images[1].width // block) * (images[1].height // block)
            for panel, image in zip(panels, images):
                bounds = (max(1, panel.winfo_width()-16), max(1, panel.winfo_height()-16))
                image.thumbnail(bounds, Image.Resampling.LANCZOS)
                panel.preview = ImageTk.PhotoImage(image)
                panel.configure(image=panel.preview, text="")
            status.configure(text=f"{w} × {h} пкс    •    Блоків: {n}    •    Усі пікселі відновлено точно")
            location.configure(text=str(folder))
            show.configure(state="normal")
        except Exception as error:
            status.configure(text="Змініть параметри або виберіть інше фото.")
            if folder:
                show.configure(state="normal")
            messagebox.showerror("Не вдалося обробити фото", str(error))

    def reveal():
        try:
            open_folder(folder)
        except OSError:
            messagebox.showinfo("Папка результатів", str(folder))

    tk.Label(root, text="Перестановка блоків зображення", fg=ink, bg=bg,
             font=("Segoe UI", 17, "bold")).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 10))
    bar = tk.Frame(root, bg=bg)
    bar.grid(row=1, column=0, sticky="ew", padx=20)
    pick = tk.Button(bar, text="Вибрати фото", command=choose, bg="#1358bb", fg="white",
                     activebackground="#17478d", activeforeground="white", relief="flat",
                     padx=16, pady=7, cursor="hand2")
    pick.pack(side="left")
    tk.Label(bar, text="Ключ LFSR", bg=bg, fg=ink).pack(side="left", padx=(18, 6))
    seed_box = ttk.Entry(bar, width=12)
    seed_box.insert(0, "2021")
    seed_box.pack(side="left")
    tk.Label(bar, text="Блок, пкс", bg=bg, fg=ink).pack(side="left", padx=(18, 6))
    block_box = ttk.Combobox(bar, width=5, values=(4, 8, 16, 32, 64, 128), state="readonly")
    block_box.set("32")
    block_box.pack(side="left")
    apply = ttk.Button(bar, text="Застосувати", command=run, state="disabled")
    apply.pack(side="left", padx=12)
    show = ttk.Button(bar, text="Відкрити папку", command=reveal, state="disabled")
    show.pack(side="right")

    area = tk.Frame(root, bg=bg)
    area.grid(row=2, column=0, sticky="nsew", padx=14, pady=16)
    area.rowconfigure(0, weight=1)
    panels = []
    for i, title in enumerate(("Оригінал", "Зашифроване", "Відновлене")):
        area.columnconfigure(i, weight=1, uniform="photos")
        card = tk.Frame(area, bg="white")
        card.grid(row=0, column=i, sticky="nsew", padx=6)
        card.grid_propagate(False)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)
        tk.Label(card, text=title, bg="white", fg=ink,
                 font=("Segoe UI", 11, "bold")).grid(row=0, column=0, pady=(12, 4))
        panel = tk.Label(card, text="—", bg="white", fg=muted)
        panel.grid(row=1, column=0, sticky="nsew")
        panels.append(panel)
    status = tk.Label(root, text="Натисніть «Вибрати фото». Програма обробить його автоматично.",
                      bg=bg, fg=ink, anchor="w")
    status.grid(row=3, column=0, sticky="ew", padx=20)
    location = tk.Label(root, text="Результати зберігаються поруч із вибраним фото.",
                        fg=muted, bg=bg, anchor="w", width=1)
    location.grid(row=4, column=0, sticky="ew", padx=20, pady=(2, 14))
    root.mainloop()
    worker.shutdown(wait=False)


# Попередні команди термінала також працюють.
def console():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default=Path(__file__).with_name("frame.jpg"))
    parser.add_argument("--block", type=int, default=32)
    parser.add_argument("--seed", type=int, default=2021)
    parser.add_argument("--key", help="Відновити кадр за файлом ключа")
    parser.add_argument("--out", default="result")
    args = parser.parse_args()
    try:
        if args.key:
            key = json.loads(Path(args.key).read_text(encoding="utf-8"))
            image = decrypt(read_photo(args.input), key)
            folder = new_folder(args.out)
            image.save(folder / "restored.png")
        else:
            folder, _ = process(args.input, args.block, args.seed, args.out)
            print("Усі пікселі відновлено точно.")
        print(f"Результати збережено в папці {folder.resolve()}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        console()
