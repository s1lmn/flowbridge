"""Record the real loopback UI; add a Russian subtitle track below the viewport."""

import os
import subprocess
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

out = Path(".local/media")
out.mkdir(parents=True, exist_ok=True)
captions = []
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.getenv("FB_BROWSER_PATH") or None,
        args=["--disable-dev-shm-usage", "--disable-gpu"],
    )
    size = {"width": 1440, "height": 810}
    page = browser.new_page(viewport=size, record_video_dir=str(out), record_video_size=size, locale="ru-RU")
    page.set_default_timeout(14000)
    video = page.video
    started = time.monotonic()

    def wait(sec):
        page.wait_for_timeout(int(sec * 1000))

    def title(text):
        captions.append((time.monotonic() - started, text))

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def click(item):
        item.hover()
        wait(0.4)
        item.click()

    def close():
        click(page.get_by_role("button", name="Закрыть", exact=True))

    def send(name):
        click(button("Тестовый заказ"))
        page.get_by_role("radio", name=name).check()
        wait(1.8)
        click(button("Отправить событие"))

    def success():
        expect(page.locator(".runTitle")).to_contain_text("Доставлено", timeout=15000)

    page.goto("http://127.0.0.1:3181/")
    page.evaluate("document.fonts.ready")
    title("FlowBridge  /  Локальная лаборатория Northline. Все заказы синтетические.")
    wait(2.5)
    click(button("Открыть демо"))
    count = page.locator(".record strong")
    before = int(count.inner_text())
    title(f"Старт: {before} записей в CRM. Справа счётчик получателя, слева история доставки.")
    wait(3.4)
    title("Заказ № 1  /  Склад вернёт временную ошибку HTTP 500.")
    send("Склад недоступен")
    success()
    assert "HTTP 500" in page.locator(".timeline").inner_text()
    title("Склад: две попытки. CRM: одна. Повторился только неудачный шаг.")
    wait(4.7)
    close()
    expect(count).to_have_text(str(before + 1), timeout=9000)
    title(f"В CRM теперь {before + 1} записей. Подтверждена ровно одна новая запись.")
    wait(2.8)
    title("Заказ № 2  /  CRM отклонит запрос. Автоматический повтор не нужен.")
    send("Отказ CRM")
    expect(page.locator(".runTitle")).to_contain_text("Ошибка", timeout=12000)
    event = page.locator(".runTitle strong").inner_text()
    title("Ответ 422. Событие осталось в очереди ошибок, предыдущие шаги сохранены.")
    wait(3)
    close()
    click(page.get_by_role("navigation").get_by_role("button", name="Очередь ошибок"))
    wait(2.2)
    click(page.get_by_text(event, exact=True))
    title("Проверяем преобразованные поля перед повтором шага CRM.")
    page.locator(".replay").scroll_into_view_if_needed()
    wait(3.5)
    page.locator(".replay input").check()
    title("Снимаем отказ в симуляторе и подтверждаем повтор с тем же ключом.")
    wait(1.5)
    click(button("Повторить шаг"))
    wait(1.5)
    click(button("Подтвердить"))
    success()
    page.locator(".runTitle").scroll_into_view_if_needed()
    title("Доставка восстановлена. Повтор склада не понадобился.")
    wait(4)
    close()
    click(page.get_by_role("navigation").get_by_role("button", name="Обзор"))
    expect(count).to_have_text(str(before + 2), timeout=10000)
    title("Заказ № 3  /  CRM приняла заказ, но соединение оборвалось.")
    send("Потерян ответ")
    page.locator(".replay").scroll_into_view_if_needed(timeout=12000)
    title("Итог неизвестен. Повтор заблокирован до сверки по номеру заказа.")
    wait(3.8)
    click(button("Сверить с получателем"))
    success()
    title("Запись найдена. Следующий шаг выполнен без повторной отправки в CRM.")
    wait(3.7)
    close()
    expect(count).to_have_text(str(before + 3), timeout=11000)
    click(button("7 дней"))
    title("График за семь дней открывает реальные запуски выбранного интервала.")
    wait(1.4)
    bucket = page.locator(".bucket").last
    bucket.hover()
    wait(1.8)
    click(bucket)
    page.locator(".runTable").wait_for()
    wait(2.2)
    click(page.get_by_role("navigation").get_by_role("button", name="Обзор"))
    expect(count).to_have_text(str(before + 3))
    title(f"Итог  /  Было {before} → стало {before + 3}. Три новых заказа, три записи в CRM.")
    wait(max(4, 68 - (time.monotonic() - started)))
    print("Browser steps complete", round(time.monotonic() - started, 2), "s", flush=True)
    page.close()
    source = video.path()
    browser.close()

filters = ["fps=15", "pad=iw:ih+90:0:0:0x10252d"]
for i, (moment, text) in enumerate(captions):
    path = out / f"line-{i}.txt"
    path.write_text(text, encoding="utf-8")
    end = captions[i + 1][0] if i + 1 < len(captions) else 400
    filters.append(
        f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:textfile={path}:fontsize=24:fontcolor=white:x=44:y=h-57:enable='between(t,{moment:.2f},{end:.2f})'"
    )
subprocess.run(
    [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "fast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        "docs/flowbridge.mp4",
    ],
    check=True,
)
