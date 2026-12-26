"""Run the built app in two isolated browsers and exercise the classroom workflow."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import Page, expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def test_server():
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("Build the frontend before running this test.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with TemporaryDirectory(prefix="botany-browser-") as temp:
        env = os.environ.copy()
        env.pop("DASHSCOPE_API_KEY", None)
        env["BOTANY_DATA_DIR"] = temp
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host",
             "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            env=env, cwd=ROOT, stdin=subprocess.DEVNULL,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError(f"Test server exited ({server.returncode}).")
                try:
                    with urlopen(f"{base}/api/plants", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.15)
            else:
                raise RuntimeError("Timed out waiting for test server.")
            yield base
        finally:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def capture(page: Page, directory: Path | None, name: str):
    if directory:
        page.evaluate("""() => Promise.all(Array.from(document.images)
            .filter(img => img.getBoundingClientRect().top < innerHeight)
            .map(img => img.decode()))""")
        page.screenshot(path=directory / f"{name}.png", animations="disabled")


def check_mobile_width(page: Page):
    width, content = page.evaluate(
        "() => [window.innerWidth, document.documentElement.scrollWidth]"
    )
    assert content <= width + 1, f"Content overflows horizontally ({content} > {width}) on {page.url}"


def desktop_atlas(page: Page, base: str, screens: Path | None):
    page.goto(base)
    expect(page.get_by_role("heading", name="食用植物图鉴")).to_be_visible()
    expect(page.locator(".plant-card")).to_have_count(128)
    capture(page, screens, "desktop-home")
    page.get_by_role("searchbox").fill("土豆")
    expect(page.locator(".plant-card")).to_have_count(1)
    page.get_by_role("link", name=re.compile("马铃薯")).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("马铃薯")
    expect(page.get_by_text("课件出处", exact=True)).to_be_visible()
    page.get_by_role("button", name="收藏知识卡").click()
    expect(page.get_by_role("button", name=re.compile("取消收藏"))).to_have_attribute("aria-pressed", "true")
    page.reload()
    expect(page.get_by_role("button", name=re.compile("取消收藏"))).to_be_visible()
    capture(page, screens, "desktop-card")
    page.get_by_role("link", name="并排对照").click()
    expect(page.get_by_label("左侧植物")).to_have_value("potato")
    expect(page.get_by_label("右侧植物")).to_have_value("sweet-potato")
    page.get_by_label("右侧植物").select_option("tomato")
    expect(page.get_by_role("heading", name="番茄")).to_be_visible()
    page.get_by_role("navigation").get_by_role("link", name="我的标本册").click()
    page.get_by_role("button", name=re.compile("收藏的知识卡")).click()
    expect(page.get_by_role("heading", name="马铃薯")).to_be_visible()


def check_capture_text(page: Page):
    expect(page.get_by_role("checkbox")).to_have_count(0)
    expect(page.locator("main")).not_to_contain_text(
        re.compile(r"拍植株|拍食材|千问|Qwen|阿里云|百炼|密钥|API Key|尚未配置|观察到的特征"
                   r"|哪一种最像你看到的|识别结果仅供学习|请勿据此判断能否食用", re.I)
    )


def mobile_observation(page: Page, guest: Page, base: str, screens: Path | None):
    page.goto(base)
    expect(page.get_by_role("heading", name="食用植物图鉴")).to_be_visible()
    check_mobile_width(page)
    capture(page, screens, "mobile-home")
    page.locator("main").get_by_role("link", name="拍照识物").click()
    start = page.get_by_role("button", name="开始识别")
    expect(start).to_be_disabled()
    capture(page, screens, "mobile-camera")
    check_capture_text(page)
    page.get_by_label("从相册选图", exact=True).set_input_files(
        ROOT / "frontend/public/images/broccoli.webp"
    )
    expect(start).to_be_enabled()
    capture(page, screens, "mobile-preview")
    with page.expect_response(base + "/api/identify") as upload:
        start.click()
    # Chromium may omit multipart bodies from request events. The response
    # distinguishes automatic recognition without a key from manual recording.
    assert upload.value.status == 200
    assert upload.value.json()["status"] == "unavailable"
    expect(page.get_by_text(re.compile("暂时无法识别"))).to_be_visible()
    check_capture_text(page)
    page.get_by_role("button", name="手动查找或更正名称").click()
    page.get_by_label("植物名称").fill("西蓝花")
    page.get_by_role("button", name="西兰花", exact=True).click()
    page.get_by_label("观察笔记").fill("图鉴插图练习：花球上有许多未开放的花蕾。")
    check_mobile_width(page)
    capture(page, screens, "mobile-capture")
    page.get_by_role("button", name="存入我的标本册").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("我的标本册")
    page.get_by_role("link", name=re.compile("西兰花")).click()
    page.get_by_role("button", name="编辑观察").click()
    note = "重新查看图鉴，记录的是花蕾和嫩花梗。"
    page.get_by_label("观察笔记").fill(note)
    page.get_by_role("button", name="保存更正").click()
    expect(page.get_by_text(note, exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text(note, exact=True)).to_be_visible()
    share_url = page.url.replace("#/observation/", "#/shared/")
    assert share_url != page.url
    guest.goto(share_url)
    expect(guest.get_by_role("link", name="返回班级展厅")).to_be_visible()
    page.get_by_role("button", name="分享预览").click()
    expect(page.get_by_role("heading", name="分享到班级展厅")).to_be_visible()
    page.get_by_role("button", name="确认分享").click()
    expect(page.get_by_role("button", name="撤回分享")).to_be_visible()
    guest.reload()
    expect(guest.get_by_role("heading", level=1)).to_have_text("西兰花")
    expect(guest.get_by_text(note, exact=True)).to_be_visible()
    expect(guest.get_by_role("button", name="编辑观察")).to_have_count(0)
    capture(guest, screens, "desktop-shared")
    guest.get_by_role("navigation").get_by_role("link", name="班级展厅").click()
    expect(guest.get_by_role("heading", level=3, name="西兰花")).to_be_visible()
    guest.set_viewport_size({"width": 390, "height": 844})
    check_mobile_width(guest)
    capture(guest, screens, "mobile-gallery-shared")
    guest.set_viewport_size({"width": 1440, "height": 960})
    page.get_by_role("button", name="撤回分享").click()
    expect(page.get_by_role("button", name="分享预览")).to_be_visible()
    guest.goto(share_url)
    expect(guest.get_by_role("link", name="返回班级展厅")).to_be_visible()
    guest.get_by_role("link", name="返回班级展厅").click()
    expect(guest.get_by_role("heading", name="展厅正在等待第一份标本")).to_be_visible()
    page.goto(base + "/#/capture")
    page.get_by_label("从相册选图", exact=True).set_input_files(
        ROOT / "frontend/public/images/potato.webp"
    )
    check_capture_text(page)
    page.get_by_role("button", name="仅记录照片，手动填写").click()
    page.get_by_label("植物名称").fill("土豆")
    page.get_by_role("button", name="马铃薯", exact=True).click()
    page.get_by_role("button", name="存入我的标本册").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("我的标本册")
    expect(page.get_by_role("heading", level=3, name="马铃薯")).to_be_visible()


def delete_observations(page: Page, guest: Page, base: str, screens: Path | None):
    page.reload()
    trash = page.get_by_role("button", name="删除标本 · 马铃薯", exact=True)
    dialog = page.get_by_role("dialog", name="删除这份标本？")
    confirm = dialog.get_by_role("button", name="确认删除")
    expect(trash).to_be_visible()
    check_mobile_width(page)
    capture(page, screens, "mobile-delete-list")
    trash.click()
    expect(dialog).to_contain_text("马铃薯")
    expect(dialog).not_to_contain_text("分享链接")
    expect(dialog.get_by_role("button", name="取消")).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(page.locator(".obs-card")).to_have_count(2)

    trash.click()
    page.route("**/api/observations/*", lambda route: route.fulfill(
        status=503, json={"detail": "暂时无法删除标本，请稍后重试。"}), times=1)
    confirm.click()
    expect(dialog.get_by_role("alert")).to_contain_text("请稍后重试")
    expect(page.locator(".obs-card")).to_have_count(2)
    confirm.click()
    expect(page.get_by_text("标本已删除", exact=True)).to_be_visible()
    expect(page.locator(".obs-card")).to_have_count(1)
    page.reload()
    expect(page.locator(".obs-card")).to_have_count(1)
    page.get_by_role("link", name=re.compile("西兰花")).click()
    page.get_by_role("button", name="分享预览").click()
    page.get_by_role("button", name="确认分享").click()
    expect(page.get_by_role("button", name="撤回分享")).to_be_visible()
    guest.goto(page.url.replace("#/observation/", "#/shared/"))
    expect(guest.get_by_role("heading", level=1)).to_have_text("西兰花")
    expect(guest.get_by_role("button", name=re.compile("删除标本"))).to_have_count(0)
    photo = base + guest.locator(".record img").get_attribute("src")
    assert guest.request.get(photo).status == 200

    page.reload()
    delete = page.get_by_role("button", name="删除标本", exact=True)
    delete.click()
    expect(dialog).to_contain_text("分享链接也会失效")
    check_mobile_width(page)
    capture(page, screens, "mobile-delete-confirm")
    dialog.get_by_role("button", name="取消").click()
    expect(delete).to_be_visible()
    delete.click()
    confirm.click()
    expect(page).to_have_url(base + "/#/notebook")
    expect(page.get_by_role("heading", name="标本册里还没有观察照片")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="标本册里还没有观察照片")).to_be_visible()
    guest.reload()
    expect(guest.get_by_role("link", name="返回班级展厅")).to_be_visible()
    assert guest.request.get(photo).status == 404
    guest.get_by_role("link", name="返回班级展厅").click()
    expect(guest.get_by_role("heading", name="展厅正在等待第一份标本")).to_be_visible()


def desktop_delete(page: Page, base: str, screens: Path | None):
    # The desktop user already bookmarked this plant in desktop_atlas.
    page.goto(base + "/#/capture")
    page.get_by_label("从相册选图", exact=True).set_input_files(
        ROOT / "frontend/public/images/potato.webp"
    )
    page.get_by_role("button", name="仅记录照片，手动填写").click()
    page.get_by_label("植物名称").fill("土豆")
    page.get_by_role("button", name="马铃薯", exact=True).click()
    page.get_by_role("button", name="存入我的标本册").click()
    trash = page.get_by_role("button", name="删除标本 · 马铃薯", exact=True)
    expect(trash).to_be_visible()
    page.reload()
    trash.press("Enter")
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("button", name="取消")).to_be_focused()
    page.keyboard.press("Enter")
    expect(trash).to_be_focused()
    trash.press("Enter")
    expect(dialog).to_be_visible()
    capture(page, screens, "desktop-delete-confirm")
    page.keyboard.press("Tab")
    expect(dialog.get_by_role("button", name="确认删除")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", name="标本册里还没有观察照片")).to_be_visible()
    page.reload()
    page.get_by_role("button", name=re.compile("收藏的知识卡")).click()
    expect(page.get_by_role("heading", name="马铃薯")).to_be_visible()


def capture_regressions(page: Page, base: str, screens: Path | None):
    picker = page.get_by_label("从相册选图", exact=True)
    manual = page.get_by_role("button", name="仅记录照片，手动填写")
    field = page.get_by_label("植物名称")
    photo = ROOT / "frontend/public/images/potato.webp"

    def make_draft():
        page.goto(base + "/#/capture")
        picker.set_input_files(photo)
        with page.expect_response(base + "/api/identify") as upload:
            manual.click()
        payload = upload.value.json()
        assert payload["status"] == "manual"
        expect(field).to_be_visible()
        return base + "/api/photos/" + payload["photo_id"]

    for entered, slug in (("自定义青菜", None), ("另一个名字", None), ("土豆", "potato"),
                          ("地瓜", None), ("", None)):
        url = make_draft()
        if entered == "另一个名字":
            field.fill("土豆")
            page.get_by_role("button", name="马铃薯", exact=True).click()
            page.get_by_role("button", name="手动查找或更正名称").click()
        field.fill(entered)
        with page.expect_response(base + "/api/observations") as saved:
            page.get_by_role("button", name="存入我的标本册").click()
        record = saved.value.json()
        expected = entered or "待定植物"
        assert (record["name"], record["slug"]) == (expected, slug)
        expect(page.get_by_role("heading", level=1)).to_have_text("我的标本册")
        page.reload()
        expect(page.get_by_role("heading", level=3, name=expected, exact=True)).to_be_visible()
        assert page.request.get(url).status == 200

    oversized = {"name": "too-large.jpg", "mimeType": "image/jpeg", "buffer": bytes(12 * 1024 * 1024 + 1)}
    page.goto(base + "/#/capture")
    picker.set_input_files(photo)
    start = page.get_by_role("button", name="开始识别")
    expect(start).to_be_enabled()
    picker.set_input_files(oversized)
    expect(page.get_by_role("alert")).to_contain_text("图片过大")
    expect(page.locator(".upload-area img")).to_have_count(0)
    expect(start).to_be_disabled()
    expect(manual).to_be_disabled()
    check_mobile_width(page)
    capture(page, screens, "mobile-oversized")

    url = make_draft()
    note = "更换角度后继续记录"
    page.get_by_label("观察笔记").fill(note)
    with page.expect_response(lambda r: r.url == url and r.request.method == "DELETE") as deleted:
        picker.set_input_files(ROOT / "frontend/public/images/broccoli.webp")
    assert deleted.value.status == 204
    assert page.request.get(url).status == 404
    with page.expect_response(base + "/api/identify") as upload:
        manual.click()
    new_url = base + "/api/photos/" + upload.value.json()["photo_id"]
    expect(page.get_by_label("观察笔记")).to_have_value(note)
    assert page.request.get(new_url).status == 200
    with page.expect_response(lambda r: r.url == new_url and r.request.method == "DELETE") as deleted:
        page.get_by_role("link", name="返回图鉴").click()
    assert deleted.value.status == 204
    assert page.request.get(new_url).status == 404


def course_filters(page: Page, base: str, screens: Path | None, *, mobile: bool):
    page.goto(base + "/#/atlas")
    cards = page.locator(".plant-card")
    search = page.get_by_role("searchbox")
    expect(cards).to_have_count(128)
    page.evaluate("""async () => {
        const tiles = document.querySelectorAll(".plant-image img");
        await Promise.all([...tiles].map(img => { img.loading="eager"; return img.decode(); }));
    }""")
    if mobile:
        trigger = page.get_by_role("button", name=re.compile("^筛选"))
        dialog = page.get_by_role("dialog", name="筛选植物")
        trigger.tap()
        dialog.get_by_role("button", name="十字花科").tap()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(cards).to_have_count(128)
        trigger.tap()
        dialog.get_by_role("button", name="香料与香草").tap()
        dialog.get_by_role("combobox", name="按科筛选").select_option(label="姜科")
        dialog.get_by_role("button", name="茎", exact=True).tap()
        expect(cards).to_have_count(128)
        apply = dialog.get_by_role("button", name="查看 4 张知识卡")
        expect(apply).to_be_visible()
        check_mobile_width(page)
        capture(page, screens, "mobile-sheet")
        apply.tap()
        trigger.tap()
        dialog.get_by_role("button", name="重置").tap()
        expect(dialog.get_by_role("button", name="查看 128 张知识卡")).to_be_visible()
        dialog.get_by_role("button", name="关闭筛选").tap()
    else:
        page.get_by_role("combobox", name="按专题筛选").select_option(label="香料与香草")
        page.get_by_role("combobox", name="按科筛选").select_option(label="姜科")
        page.get_by_role("button", name="茎", exact=True).click()
    expect(cards).to_have_count(4)
    check_mobile_width(page)
    page.get_by_role("link", name=re.compile("生姜")).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("生姜")
    expect(page.locator(".reading aside .citation")).to_have_text(["香料植物"])
    check_mobile_width(page)
    page.get_by_role("link", name="返回图鉴").click()
    expect(cards).to_have_count(4)
    page.get_by_role("button", name="清除筛选").click()
    for term, plant in (("奇异果", "猕猴桃"), ("陈皮", "橘"), ("芫荽籽", "香菜"), ("毛豆", "大豆")):
        search.fill(term)
        expect(cards.get_by_role("heading", name=plant, exact=True)).to_be_visible()
    page.locator(".plant-link").first.click()
    page.get_by_role("link", name="并排对照").click()
    expect(page.get_by_label("左侧植物")).to_have_value("soybean")
    page.get_by_label("右侧植物").select_option("peanut")
    check_mobile_width(page)
    page.goto(base + "/#/atlas")
    search.fill("")
    expect(cards).to_have_count(128)
    check_mobile_width(page)


def check_course_titles(page: Page, base: str, screens: Path | None):
    for slug, titles in (("napa", ["蔬菜之王十字花科"]),
                         ("tomato", ["舌尖上的番茄", "植物四大发明"])):
        page.goto(base + "/#/plant/" + slug)
        sources = page.locator(".reading aside")
        expect(sources.locator(".citation")).to_have_text(titles)
        expect(sources.locator("summary, details")).to_have_count(0)
        assert "".join(sources.inner_text().split()) == "课件出处" + "".join(titles)
        check_mobile_width(page)
        if screens:
            sources.screenshot(path=screens / f"mobile-source-{slug}.png", animations="disabled")


def candidate_display(page: Page, base: str, screens: Path | None):
    # Only these two responses are fixtures. Exercise the actual UI for results that
    # require a configured provider in normal use, without submitting student photos.
    outputs = [
        {"status": "matched", "candidates": [{"name": "土豆", "slug": "potato"}]},
        {"status": "candidates", "candidates": [{"name": "甘蓝", "slug": None,
                                               "related": ["cabbage", "broccoli", "cauliflower"]}]},
    ]
    def reply(route):
        # Keep the real draft ID so navigating away still exercises draft cleanup.
        # The intercepted browser upload does not always include its file bytes.
        # Supply the same illustration to the isolated server for this mock response.
        file = "potato.webp" if outputs[0]["status"] == "matched" else "broccoli.webp"
        response = page.request.post(base + "/api/identify", multipart={
            "mode": "auto", "request_id": "candidate-" + file,
            "file": {"name": file, "mimeType": "image/webp",
                     "buffer": (ROOT / "frontend/public/images" / file).read_bytes()},
        })
        original = response.json()
        assert original["status"] == "unavailable"
        route.fulfill(json={"photo_id": original["photo_id"], "message": "千问模拟响应",
                            "model": "Qwen", "evidence": "千问观察到的特征", **outputs.pop(0)})

    page.route("**/api/identify", reply)
    for label in ("马铃薯", "甘蓝"):
        page.goto(base + "/#/capture")
        page.reload()
        page.get_by_label("从相册选图", exact=True).set_input_files(
            ROOT / "frontend/public/images" / ("potato.webp" if label == "马铃薯" else "broccoli.webp")
        )
        check_capture_text(page)
        page.get_by_role("button", name="开始识别").click()
        if label == "甘蓝":
            expect(page.get_by_role("button", name="甘蓝", exact=True)).to_be_visible()
            check_capture_text(page)
            page.get_by_role("button", name="甘蓝", exact=True).click()
            page.get_by_role("button", name=re.compile("西兰花")).click()
        link = page.get_by_role("link", name="在新页读完整知识卡")
        expect(link).to_have_attribute("href", "#/plant/" + ("potato" if label == "马铃薯" else "broccoli"))
        check_capture_text(page)
        check_mobile_width(page)
        capture(page, screens, "mobile-mock-" + ("matched" if label == "马铃薯" else "candidates"))
        if screens and label == "马铃薯":
            page.screenshot(path=screens / "mobile-mock-full.png", full_page=True, animations="disabled")
        page.get_by_role("link", name="返回图鉴").click()
        expect(page.get_by_role("heading", name="食用植物图鉴")).to_be_visible()
    page.unroute("**/api/identify", reply)


def mobile_navigation(page: Page, base: str, screens: Path | None):
    page.goto(base)
    page.reload()
    nav = page.get_by_role("navigation", name="主导航")
    expect(nav.get_by_role("link")).to_have_text(["图鉴", "识物", "标本册", "展厅"])
    cards = page.locator(".plant-card")
    expect(cards).to_have_count(128)
    # Deep in the collection, both the explicit back link and browser back
    # should restore the same row in the atlas.
    item = cards.nth(34).get_by_role("link")
    item.scroll_into_view_if_needed()
    item.evaluate("link => link.scrollIntoView({block:'center'})")
    y = page.evaluate("window.scrollY")
    assert y > 1000
    for use_back in (False, True):
        item.tap()
        back = page.get_by_role("link", name="返回图鉴")
        expect(back).to_be_visible()
        if use_back:
            page.go_back()
        else:
            back.tap()
        expect(item).to_be_in_viewport()
        assert abs(page.evaluate("window.scrollY") - y) < 4
    nav.get_by_role("link", name="图鉴").tap()
    expect(page.get_by_role("link", name="我的收藏")).to_be_in_viewport()
    page.get_by_role("button", name="收藏结球甘蓝", exact=True).tap()
    expect(page.get_by_role("button", name="取消收藏结球甘蓝")).to_be_visible()
    page.get_by_role("link", name="我的收藏").tap()
    expect(page).to_have_url(base + "/#/notebook/favorites")
    page.reload()
    expect(cards).to_have_count(1)
    expect(nav.locator('[aria-current="page"]')).to_have_text("标本册")
    capture(page, screens, "mobile-favorites")
    cards.first.get_by_role("link").tap()
    expect(page.get_by_role("heading", level=1)).to_have_text("结球甘蓝")
    page.get_by_role("link", name="返回我的收藏").tap()
    expect(cards).to_have_count(1)
    page.get_by_role("button", name="取消收藏结球甘蓝").tap()
    expect(page.get_by_role("heading", name="还没有收藏知识卡")).to_be_visible()
    nav.get_by_role("link", name="展厅").tap()
    expect(page.get_by_role("heading", level=1)).to_have_text("班级展厅")
    nav.get_by_role("link", name="标本册").tap()
    expect(page.get_by_role("button", name=re.compile("我的观察"))).to_have_attribute("aria-pressed", "true")
    nav.get_by_role("link", name="识物").tap()
    expect(page.get_by_label("调用相机")).to_have_attribute("capture", "environment")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="拍一张").tap()
    chooser.value.set_files(ROOT / "frontend/public/images/orange.webp")
    expect(page.get_by_role("button", name="开始识别")).to_be_enabled()
    nav.get_by_role("link", name="图鉴").tap()
    page.get_by_role("button", name="藻体", exact=True).tap()
    expect(page.get_by_role("button", name="藻体", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(cards).to_have_count(1)
    page.get_by_role("button", name="清除筛选").tap()
    search = page.get_by_role("searchbox")
    search.fill("土豆")
    page.get_by_role("button", name="筛选", exact=True).tap()
    sheet = page.get_by_role("dialog", name="筛选植物")
    sheet.get_by_role("button", name="水果与坚果").tap()
    expect(sheet.get_by_role("button", name="查看 0 张知识卡")).to_be_visible()
    sheet.get_by_role("button", name="重置").tap()
    sheet.get_by_role("button", name="查看 1 张知识卡", exact=True).tap()
    expect(search).to_have_value("土豆")
    expect(cards).to_have_count(1)
    page.get_by_role("button", name="清除筛选").tap()


def mobile_layouts(page: Page, base: str, screens: Path | None):
    nav = page.get_by_role("navigation")
    for width, height in [(320, 568), (360, 740), (390, 844), (430, 932), (768, 1024), (844, 390)]:
        page.set_viewport_size({"width": width, "height": height})
        for name, path, selector in [
            ("home", "/", ".plant-grid"), ("card", "/plant/orange", ".knowledge-card"),
            ("compare", "/compare/potato/sweet-potato", ".compare-table"),
            ("camera", "/capture", ".capture-example"), ("notebook", "/notebook", ".notebook-page"),
            ("gallery", "/gallery", ".gallery-page h3")
        ]:
            page.goto(base + "/#" + path)
            expect(page.locator(selector)).to_be_visible()
            check_mobile_width(page)
            expect(nav).to_be_in_viewport(ratio=0.99)
            expect(nav.locator('[aria-current="page"]')).to_have_count(1)
            if width in (320, 390, 430, 844):
                capture(page, screens, f"mobile-{name}-{width}")
            if name == "home":
                page.get_by_role("button", name="筛选", exact=True).tap()
                sheet = page.get_by_role("dialog", name="筛选植物")
                expect(sheet.get_by_role("button", name="重置")).to_be_in_viewport()
                assert sheet.evaluate("node => node.scrollWidth <= node.clientWidth")
                sheet.get_by_role("button", name="关闭筛选").tap()
            # The fixed navigation must never cover the last action on a long page.
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            assert page.evaluate("""() => {
                const last = document.querySelector('main').lastElementChild;
                return last.getBoundingClientRect().bottom <= document.querySelector('.mobile-nav').getBoundingClientRect().top + 1;
            }"""), (name, width)


def desktop_phone_preview(page: Page, base: str, screens: Path | None):
    page.goto(base + "/mobile-preview.html")
    frame = page.frame_locator("iframe")
    expect(frame.locator(".plant-card")).to_have_count(128)
    capture(page, screens, "desktop-mobile-preview")
    for width in (320, 430, 390):
        page.get_by_text(f"{width} px", exact=True).click()
        assert page.locator("iframe").bounding_box()["width"] == width
        expect(frame.locator(".mobile-nav")).to_be_visible()
    frame.get_by_role("link", name="识物", exact=True).click()
    expect(frame.get_by_role("heading", level=1)).to_have_text("拍照识物")
    manifest = page.request.get(base + "/manifest.webmanifest").json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/"
    for icon in [entry["src"] for entry in manifest["icons"]] + ["/apple-touch-icon.png"]:
        response = page.request.get(base + icon)
        assert response.ok and response.headers["content-type"].startswith("image/png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=Path, help="Installed Chrome or Edge executable")
    parser.add_argument("--screens", type=Path, help="Optional screenshot directory")
    args = parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    with test_server() as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(args.browser) if args.browser else None, headless=True
        )
        try:
            desktop = browser.new_context(viewport={"width": 1440, "height": 960}, locale="zh-CN")
            mobile = browser.new_context(viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True, locale="zh-CN")
            reader, author = desktop.new_page(), mobile.new_page()
            errors = []
            for page in (reader, author):
                page.on("pageerror", lambda error: errors.append(str(error)))
            desktop_atlas(reader, base, args.screens)
            mobile_observation(author, reader, base, args.screens)
            delete_observations(author, reader, base, args.screens)
            desktop_delete(reader, base, args.screens)
            capture_regressions(author, base, args.screens)
            course_filters(reader, base, args.screens, mobile=False)
            course_filters(author, base, args.screens, mobile=True)
            check_course_titles(author, base, args.screens)
            candidate_display(author, base, args.screens)
            mobile_navigation(author, base, args.screens)
            mobile_layouts(author, base, args.screens)
            desktop_phone_preview(reader, base, args.screens)
            assert not errors, f"Unhandled frontend errors: {errors}"
        finally:
            browser.close()
    print("Passed atlas, filters, navigation, capture, drafts, sharing, deletion, mock results, six touch layouts, desktop preview and manifest.")


if __name__ == "__main__":
    main()
