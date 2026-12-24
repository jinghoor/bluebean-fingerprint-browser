"""Local HTTP responses and real native-menu actions for the TikTok download test."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import struct
import time
from urllib.parse import urlsplit


def sample():
    """Use Chromium's local AV test asset when available, otherwise just exercise the container."""
    if path := os.environ.get("BLUEBEAN_TEST_MP4"):
        return Path(path).read_bytes()

    def box(kind, body):
        return struct.pack(">I4s", len(body) + 8, kind) + body

    def track(kind):
        return box(b"trak", box(b"mdia", box(b"hdlr", bytes(8) + kind + bytes(12))))

    return (box(b"ftyp", b"isom\0\0\0\0isom") + box(b"moov", track(b"vide") + track(b"soun"))
            + box(b"mdat", bytes(100)))


class DownloadFixture:
    def __init__(self, out, host):
        self.folder = out / "Downloads"
        self.folder.mkdir()
        self.origin = host
        self.requests = []
        self.video = sample()
        self.mode = "ok"
        self.held = None

    def intercept(self, ws, seq, params):
        url = params["request"]["url"]
        parts = urlsplit(url)
        if parts.scheme == "blob":
            ws.send(json.dumps({"id": seq, "method": "Fetch.continueRequest",
                                "params": {"requestId": params["requestId"]}}))
            return True
        if params["resourceType"] not in {"Fetch", "XHR"}:
            return False
        self.requests.append(url)
        status, body, mime = 200, b"", "text/html"
        match = re.fullmatch(r"/@[a-zA-Z0-9_.]*/video/(\d+)/", parts.path)
        if match and parts.hostname == "www.tiktok.com":
            vid = match[1]
            play = f"https://v16-webapp-prime.tiktok.com/media/{vid}"
            if self.mode == "foreign":
                play = "https://tiktok.com.invalid/fake"
            item = {"id": "7100000000000000099" if self.mode == "mismatch" else vid,
                    "author": {"uniqueId": "creator.1"}, "privateItem": self.mode == "private",
                    "video": {"playAddr": play, "downloadAddr": "https://www.tiktok.com/watermarked"}}
            if self.mode == "marked":
                item["video"]["isWatermark"] = True
            detail = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": item}}}}
            body = ('<script type="application/json" id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'
                    + json.dumps(detail) + '</script>').encode()
            if self.mode == "login":
                body = b"<html>Sign in</html>"
        elif parts.hostname == "v16-webapp-prime.tiktok.com" and parts.path.startswith("/media/"):
            mime, body = "video/mp4", self.video
            if self.mode == "hold":
                self.held = params["requestId"]
                return True
            if self.mode == "html":
                body = b"<html>Not a video</html>"
            if self.mode == "truncated":
                body = body[:-96]
            if self.mode == "silent":
                body = body.replace(b"soun", b"junk")
            if self.mode == "denied":
                status, body = 403, b"Forbidden"
        else:
            status = 404
        headers = {"Content-Type": mime, "Content-Length": str(len(body)),
                   "Access-Control-Allow-Origin": self.origin, "Access-Control-Allow-Credentials": "true",
                   "Cache-Control": "no-store"}
        if self.mode == "large" and mime == "video/mp4":
            headers["Content-Length"] = str(150 * 1024 * 1024 + 1)
        ws.send(json.dumps({"id": seq, "method": "Fetch.fulfillRequest", "params": {
            "requestId": params["requestId"], "responseCode": status,
            "responseHeaders": [{"name": k, "value": v} for k, v in headers.items()],
            "body": base64.b64encode(body).decode("ascii")}}))
        return True

    def exercise(self, page, gesture, post_click, wait, windows, targets, check, dismiss):
        assert not list(self.folder.iterdir())
        tabs = set(targets())
        origin = page.evaluate("location.href")
        # Neither the site's contextmenu interception nor its main-world fetch
        # and click handlers should be able to redirect the transfer.
        page.evaluate("""window.fetch = () => {throw Error('site fetch')};
            HTMLAnchorElement.prototype.click = () => {throw Error('site click')};""")

        def click(card, *, only_measure=False):
            before = windows()
            position = gesture(page, card)
            # A download notification can appear while the next menu opens.
            opened = wait(lambda: {h for h, (_, height) in windows().items()
                                   if h not in before and height >= 300}, 4)
            assert len(opened) == 1
            menu = next(iter(opened))
            size = windows()[menu]
            print("Download gesture", card, self.mode, size, flush=True)
            # Known desktop scale, clean profile, four opening commands.
            # Confirm an extra row before clicking near Save link as.
            time.sleep(.18)
            if only_measure:
                dismiss(max(before, key=lambda h: before[h][0] * before[h][1]))
            else:
                assert size[1] >= (510 if card == "search" else 360), size
                post_click(menu, 116, 167)
            wait(lambda: menu not in windows(), 4)
            assert page.evaluate("[location.href,scrollX,scrollY]") == [origin, *position]
            assert set(targets()) == tabs
            return size[1]

        def has_notice(text):
            tree = page.send("DOM.getDocument", {"depth": -1, "pierce": True})
            return text in json.dumps(tree, ensure_ascii=False)

        video_height = click("hover", only_measure=True)
        for card in ("profile", "plainPlayer"):
            check(click(card, only_measure=True) == video_height - 28, card + " no extra row")
        check(not self.requests, "opening and dismissing menus makes no requests")

        for card, author, digit in [("search", "one", 1), ("hover", "two", 2),
                                    ("overlay", "two", 4), ("feed", "", 5)]:
            vid = str(7100000000000000000 + digit)
            expected = self.folder / f"creator.1_{vid}.mp4"
            start = len(self.requests)
            click(card)
            wait(lambda: expected.exists() and expected.stat().st_size == len(self.video), 8)
            check(expected.read_bytes() == self.video, card + " exact saved bytes and name")
            check(self.requests[start:] == [
                self.origin + f"/@{author}/video/{vid}/?lang=en",
                f"https://v16-webapp-prime.tiktok.com/media/{vid}"], card + " exact requested post and playback URL")

        saved = set(self.folder.iterdir())
        for mode, message, count in [
            ("mismatch", "编号不匹配", 1), ("private", "公开播放", 1),
            ("foreign", "无法确认视频来源", 1), ("login", "页面没有提供作品信息", 1),
            ("marked", "原始播放地址", 1), ("denied", "无法访问作品", 2),
            ("html", "格式异常", 2), ("truncated", "格式异常", 2),
            ("silent", "缺少音轨", 2), ("large", "超过 150 MiB", 2),
        ]:
            self.mode = mode
            start = len(self.requests)
            click("hover")
            wait(lambda: has_notice(message), 5)
            check(len(self.requests) - start == count and set(self.folder.iterdir()) == saved,
                  mode + " rejected without saving")
        self.mode = "hold"
        start = len(self.requests)
        click("hover")
        wait(lambda: self.held)
        click("hover")
        check(len(self.requests) - start == 2, "repeated selection coalesced")
        # The cancellation control is inside a closed shadow root.
        root = page.send("DOM.getDocument", {"depth": -1, "pierce": True})["result"]["root"]

        def cancel_button(node):
            if node["nodeName"] == "BUTTON" and any(
                    child.get("nodeValue") == "取消" for child in node.get("children", ())):
                return node["nodeId"]
            for child in node.get("children", []) + node.get("shadowRoots", []):
                if found := cancel_button(child):
                    return found

        button = cancel_button(root)
        assert button
        quad = page.send("DOM.getBoxModel", {"nodeId": button})["result"]["model"]["content"]
        x, y = (quad[0] + quad[4]) / 2, (quad[1] + quad[5]) / 2
        for phase, mask in [("mousePressed", 1), ("mouseReleased", 0)]:
            page.send("Input.dispatchMouseEvent", {"type": phase, "x": x, "y": y,
                                                    "buttons": mask, "button": "left", "clickCount": 1})
        wait(lambda: has_notice("已取消下载"), 5)
        check(set(self.folder.iterdir()) == saved, "cancel leaves no partial file")
        check(set(targets()) == tabs and page.evaluate("location.href") == origin, "list and tabs preserved")
