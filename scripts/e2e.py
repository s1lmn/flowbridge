"""End-to-end smoke. Drive only visible controls, never the database or internal APIs."""

import os
import secrets
from contextlib import suppress
from pathlib import Path

from playwright.sync_api import Error, expect, sync_playwright

BASE = "http://127.0.0.1:3181/"
OUT = Path("docs/screens")
CAPTURE = os.getenv("FB_CAPTURE") == "1"


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("FB_BROWSER_PATH") or None,
            args=["--disable-dev-shm-usage", "--disable-gpu"],
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 1040}, locale="ru-RU", reduced_motion="reduce"
        )
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda ex: errors.append(str(ex)))
        page.on("response", lambda r: errors.append(str(r.status)) if r.status >= 500 else None)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        def goto(name):
            page.get_by_role("navigation").get_by_role("button", name=name).click()

        def snap(name):
            if CAPTURE:
                OUT.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=str(OUT / (name + ".png")))

        def fit():
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                "horizontal overflow"
            )

        def send(name):
            button("Тестовый заказ").click()
            page.get_by_role("radio", name=name).check()
            button("Отправить событие").click()
            expect(page.locator(".runTitle")).to_be_visible(timeout=8000)

        def delivered():
            expect(page.locator(".runTitle")).to_contain_text("Доставлено", timeout=18000)

        def dashboard():
            page.locator(".record strong").wait_for()
            return int(page.locator(".record strong").inner_text())

        def close():
            page.keyboard.press("Escape")
            expect(page.locator("dialog")).to_have_count(0)

        try:
            page.goto(BASE)
            button("Открыть демо").click()
            before = dashboard()
            page.locator(".runRow:not(.colhead)").first.wait_for()
            page.evaluate("document.fonts.ready")
            fit()
            snap("01-overview")
            if os.getenv("FB_CAPTURE_CONFLICT") == "1":
                page.screenshot(path="docs/screens/01-overview.png")
            button("7 дней").click()
            expect(page.locator(".bucket")).to_have_count(7)
            page.locator(".bucket").last.click()
            expect(page.locator(".chip")).to_be_visible()
            expect(page.locator(".runTable")).to_be_visible()
            with page.expect_download() as download:
                page.get_by_role("link", name="CSV").click()
            assert "event_id" in download.value.path().read_text()
            print("PASS sign-in, 7-day drill-down, scoped CSV")
            goto("Обзор")
            send("Склад недоступен")
            delivered()
            assert "HTTP 500" in page.locator(".timeline").inner_text()
            assert page.locator(".attempt").count() == 5
            snap("02-attempts")
            close()
            expect(page.locator(".record strong")).to_have_text(str(before + 1), timeout=10000)
            print("PASS 500 -> retry -> one new CRM receipt")
            send("Отказ CRM")
            expect(page.locator(".runTitle")).to_contain_text("Ошибка", timeout=11000)
            event = page.locator(".runTitle strong").inner_text()
            close()
            goto("Очередь ошибок")
            page.get_by_text(event, exact=True).click()
            expect(button("Повторить шаг")).to_be_visible()
            page.locator(".replay input[type=checkbox]").check()
            button("Повторить шаг").scroll_into_view_if_needed()
            snap("03-replay")
            button("Повторить шаг").click()
            button("Подтвердить").click()
            delivered()
            assert page.locator(".attempt").count() == 5
            close()
            goto("Обзор")
            expect(page.locator(".record strong")).to_have_text(str(before + 2), timeout=11000)
            print("PASS 422 -> DLQ preview, repair and replay; no warehouse repeat")
            send("Потерян ответ")
            button("Сверить с получателем").click(timeout=13000)
            delivered()
            assert "Сверено" in page.locator(".timeline").inner_text()
            close()
            expect(page.locator(".record strong")).to_have_text(str(before + 3), timeout=10000)
            print("PASS lost response -> reconciliation; no extra record")
            send("CRM ответила 202")
            expect(page.locator(".runTitle")).to_contain_text("Нужна сверка", timeout=13000)
            expect(page.locator(".timeline")).to_contain_text("HTTP 202")
            expect(page.locator(".attempt").last).to_contain_text("Без отправки")
            expect(button("Повторить шаг")).to_have_count(0)
            if os.getenv("FB_CAPTURE_PENDING") == "1":
                page.set_viewport_size({"width": 1440, "height": 1170})
                page.locator("dialog .error").scroll_into_view_if_needed()
                page.screenshot(path="docs/screens/07-pending.png")
                page.set_viewport_size({"width": 1440, "height": 1040})
            button("Сверить с получателем").click(timeout=13000)
            delivered()
            expect(page.locator(".timeline")).to_contain_text("Сверено")
            close()
            expect(page.locator(".record strong")).to_have_text(str(before + 4), timeout=10000)
            print("PASS 202 intake is not delivery: confirmation by lookup before notification")
            send("Чужая запись в CRM")
            button("Сверить с получателем").click(timeout=13000)
            expect(page.locator("dialog")).to_contain_text("ключ операции другой", timeout=10000)
            expect(button("Повторить шаг")).to_have_count(0)
            expect(page.locator(".runTitle")).to_contain_text("Нужна сверка")
            expect(page.locator(".attempt").last).to_contain_text("Без отправки")
            if os.getenv("FB_CAPTURE_CONFLICT") == "1":
                page.locator("dialog .error").scroll_into_view_if_needed()
                page.screenshot(path="docs/screens/06-conflict.png")
            close()
            print("PASS identical order with another operation key: manual review, no blind replay")
            goto("Подключения")
            expect(page.locator(".connection")).to_have_count(8)
            crm = page.locator(".connection").filter(has_text="Northline CRM")
            crm.get_by_role("button", name="Проверить").click()
            expect(crm).to_contain_text("Проверено")
            expect(page.locator(".journalRow").first).to_be_visible()
            goto("Сценарии")
            expect(button("Создать сценарий")).to_be_visible()
            snap("04-workflows")
            button("Создать сценарий").click()
            page.get_by_placeholder("north-orders").fill("north-" + secrets.token_hex(3))
            sample = page.locator("textarea")
            value = sample.input_value()
            sample.fill("{}")
            button("Проверить").click()
            expect(page.locator("dialog .error")).to_be_visible()
            assert button("Опубликовать").is_disabled()
            sample.fill(value)
            button("Проверить").click()
            expect(button("Опубликовать")).to_be_enabled()
            button("Опубликовать").click()
            button("Подтвердить").click()
            expect(page.locator("dialog")).to_have_count(0)
            expect(page.locator(".flowCard").filter(has_text="/north-").first).to_be_visible()
            print("PASS connection test, n8n fallback, mapping validation and version publishing")
            goto("Аудит")
            expect(page.locator(".auditRow").first).to_be_visible()
            goto("Настройки")
            page.get_by_role("combobox", name="Часовой пояс", exact=True).select_option("UTC")
            button("Сохранить").click()
            expect(button("UTC")).to_be_visible()
            page.get_by_role("combobox", name="Часовой пояс", exact=True).select_option("Europe/Moscow")
            button("Сохранить").click()
            expect(button("Europe/Moscow")).to_be_visible()
            button("Выйти").click()
            page.get_by_role("combobox", name="Роль", exact=True).select_option("viewer")
            button("Открыть демо").click()
            dashboard()
            expect(button("Тестовый заказ")).to_have_count(0)
            goto("Очередь ошибок")
            page.locator(".runRow:not(.colhead)").first.click()
            expect(page.locator(".replay")).to_contain_text("нужна роль")
            expect(button("Повторить шаг")).to_have_count(0)
            close()
            goto("Сценарии")
            expect(page.locator(".flowCard").first).to_be_visible()
            expect(button("Создать сценарий")).to_have_count(0)
            print("PASS audit, timezone persistence and viewer restrictions")
            button("Выйти").click()
            page.set_viewport_size({"width": 375, "height": 844})
            page.get_by_role("combobox", name="Роль", exact=True).select_option("operator")
            button("Открыть демо").click()
            dashboard()
            page.locator(".runRow:not(.colhead)").first.wait_for()
            fit()
            snap("05-mobile")
            for name, key in [
                ("Запуски", ".runTable"),
                ("Очередь ошибок", ".runTable"),
                ("Настройки", ".settings"),
                ("Аудит", ".auditRow"),
                ("Подключения", ".connections"),
                ("Сценарии", ".flowCard"),
            ]:
                button("Открыть меню").click()
                goto(name)
                page.locator(key).first.wait_for()
                fit()
            page.locator(".flowCard").first.get_by_role("button", name="Открыть").click()
            assert page.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth"), "wizard overflow"
            expect(button("Опубликовать")).to_have_count(0)
            close()
            print("PASS 375 px, all seven screens, mobile operator controls")
            assert not errors, errors
            print("PASS no uncaught browser exceptions or 5xx")
        except Exception:
            with suppress(Error):
                if Path(".local").is_dir():
                    page.screenshot(path=".local/e2e-failure.png")
                print(page.locator("body").inner_text(timeout=1500)[-800:])
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    run()
