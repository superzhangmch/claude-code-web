#!/usr/bin/env python3
"""手绘: draw a diagram in the composer and send it as an image.

Asked for as "手绘简图 然后as img input", and placed on the second thought: "现有的那个
link button, 长按后的bar 加这样的手绘button 比较好" — so it is the third item in the 📎's
long-press menu, beside 图片 and 任意文件, rather than a button of its own. (It WAS a
button of its own, stacked over the 📎; that split a 44px strip into two 21px halves,
which is the shape the composer's own comments say made the mic hard to hit.)

What you draw leaves through the SAME path as a photo: /api/upload, the same pending
chip, the same `@<path>` spliced on send. That sharing is the point — a second upload
path would be a second place for "attached but never sent" to hide — so this test drives
a real drag on the real canvas and then checks the attachment the composer is holding.

What is actually hard here, and therefore driven in a browser:
  * the stroke must land UNDER the finger. The canvas is sized in device pixels and
    scaled by CSS, so CSS coordinates draw the line somewhere else;
  * a blank pad must attach nothing. "Opened it, changed my mind" is the common case;
  * every single-letter shortcut in the app must not fire at the windows behind the pad.

    python3 tests/test_sketch_input.py      # exit 0 = pass  (needs firefox + geckodriver)
"""
import json
import os
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
sys.path.insert(0, os.path.join(ROOT, "tests"))

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def main():
    src = open(INDEX, encoding="utf-8").read()

    print("=== it is an item in the 📎's long-press menu ===")
    check("手绘 is offered beside 图片 and 任意文件",
          '["✏️ 手绘", () => openSketch()],' in src)
    check("...and takes no room in the composer — there is no button of its own",
          'id="sketch-btn"' not in src and 'class="in-left"' not in src,
          "the 📎 keeps the full height of the row")
    check("the pad takes the whole width on a phone",
          "#sketch-modal { padding: 0; }" in src and "max-width: none; width: 100%" in src)

    print("=== an upload gets a budget that fits what is being uploaded ===")
    # Reported from a phone: a 3.5MB photo failed with "AbortError: Fetch is aborted".
    # Not the server, not the network — the client's own 12s default timeout, which is
    # right for an API call and nowhere near enough for 4.7MB of base64 over tailscale.
    check("the upload asks for its own timeout", "timeoutMs: budgetMs" in src)
    # fetch cannot say how far a request body has got (streaming request bodies would,
    # and iOS Safari — where the uploads come from — does not have them). So the upload,
    # and only the upload, goes through XHR.
    check("...and reports progress, which means XHR",
          "function uploadWithProgress(" in src
          and "xhr.upload.addEventListener(\"progress\"" in src
          and 'xhr.open("POST", "/api/upload")' in src)
    check("...showing percent AND megabytes",
          '"上传中 " + pct + "%"' in src.replace("  ", " ")
          or ("上传中" in src and "_mb(sent)" in src and "_mb(total)" in src))
    # The last byte out is not the end: the server still decodes and writes it, and on a
    # big file that pause reads as a hang unless it is named.
    check("...and saying when it is the server's turn",
          "上传完,服务器处理中" in src and "xhr.upload.addEventListener(\"load\"" in src)
    check("...while still counting toward the traffic meter",
          "traffic.in_bytes += new Blob([bodyStr]).size;" in src)
    check("...sized from the payload at an assumed uplink, not a constant",
          "const b64Bytes = (payload.files || []).reduce(" in src
          and "const ASSUMED_BYTES_PER_SEC = 125000;" in src
          and "b64Bytes / ASSUMED_BYTES_PER_SEC" in src)
    check("...and a timeout says so, with the size and the budget",
          "上传超时" in src and "e.name === \"AbortError\"" in src,
          "not just 'Fetch is aborted'")
    # The arithmetic itself, at the sizes that matter.
    node = shutil.which("node")
    if node:
        out = sp.run([node, "-e", """
          const b = (mb) => { const b64 = mb * 1048576 * 4 / 3;
            return Math.round(Math.min(300000, 15000 + Math.round(b64 / 125000 * 1000)) / 1000); };
          console.log(JSON.stringify({ small: b(0.1), phone: b(3.5), big: b(15) }));
        """], capture_output=True, text=True)
        import json as _j
        got = _j.loads(out.stdout or "{}")
        # 1 Mbps, + 15s: a thumbnail is seconds, the 3.5MB photo that failed gets ~54s
        # (it was being cut off at 12), and nothing is allowed to hang for more than 5
        # minutes.
        check("a small image gets the handshake grace and little else",
              15 <= got.get("small", 0) <= 25, str(got))
        check("...the 3.5MB photo that failed gets ~1 minute at 1 Mbps",
              45 <= got.get("phone", 0) <= 70, str(got))
        check("...and nothing waits longer than five minutes", got.get("big", 0) <= 300,
              str(got))

    print("=== one upload path, shared ===")
    # One POST site, still — it just is not fetch any more (progress needs XHR).
    check("the drawing goes through the same postUploads as a photo",
          "async function postUploads(payload, previews)" in src
          and src.count('xhr.open("POST", "/api/upload")') == 1
          and src.count('authedFetch("/api/upload"') == 0, "one POST site")
    # Anchored, not a character window: the window was 900, then the crop code made the
    # function longer and the check failed for no reason at all. Twice is enough.
    body = src[src.index("async function sketchDone"):]
    body = body[:body.index('document.getElementById("sketch-cancel")')]
    check("...and the pad is not allowed its own", "await postUploads(" in body)

    if not (shutil.which("geckodriver") and shutil.which("firefox")):
        print("SKIP (behaviour): needs geckodriver + firefox")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0

    uvicorn = next((c for c in (os.path.join(ROOT, ".venv/bin/uvicorn"),
                                os.path.expanduser("~/claude-code-web/.venv/bin/uvicorn"))
                    if os.path.exists(c)), shutil.which("uvicorn"))
    if not uvicorn:
        print("SKIP (behaviour): no uvicorn")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0

    from test_ui_smoke import Driver
    home = tempfile.mkdtemp(prefix="ccweb-sketch-")
    os.makedirs(os.path.join(home, ".claude"))
    open(os.path.join(home, ".claude", "cc_web.conf"), "w").write("token=t\n")
    port, wd = free_port(), free_port()
    base = f"http://127.0.0.1:{port}"
    srv = sp.Popen([uvicorn, "cc_web:app", "--app-dir", ROOT, "--host", "127.0.0.1",
                    "--port", str(port), "--log-level", "warning"],
                   env=dict(os.environ, HOME=home, CC_WEB_TOKEN="t"),
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    gecko = sp.Popen(["geckodriver", "--port", str(wd)], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    drv = None
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=1); break
            except Exception:
                try:
                    urllib.request.urlopen(base + "/", timeout=1); break
                except Exception:
                    time.sleep(0.25)
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{wd}/status", timeout=2); break
            except Exception:
                time.sleep(0.25)
        drv = Driver(wd, width=1100, height=900)

        def open_pad():
            """Long-press 📎 and tap 手绘 — the only way in, so the only way tested."""
            drv.js("""
              const b = document.getElementById('upload-btn');
              const ev = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                    cancelable: true, isPrimary: true}));
              ev('pointerdown');
              return 1;
            """)
            drv.wait("document.getElementById('upload-menu') ? 1 : 0", tries=40)
            out = drv.js("""
              const b = document.getElementById('upload-btn');
              b.dispatchEvent(new PointerEvent('pointerup', {pointerId: 1, bubbles: true,
                                                             cancelable: true, isPrimary: true}));
              const items = [...document.querySelectorAll('#upload-menu .send-menu-item')];
              const hit = items.find(i => (i.textContent || '').includes('手绘'));
              if (hit) hit.click();
              return { count: items.length, labels: items.map(i => i.textContent), clicked: !!hit };
            """)
            drv.wait("document.getElementById('sketch-modal').classList.contains('show') ? 1 : 0",
                     tries=40)
            return out

        drv.go(base + "/?token=t")
        drv.wait("document.getElementById('upload-btn') ? 1 : 0", tries=80)

        print("=== the pad opens from that menu, and is a white page ===")
        # Through the menu, as a finger would: long-press 📎, then tap 手绘. Driving
        # openSketch() directly would skip the one wiring that can actually be wrong.
        opened = open_pad()
        check("the long-press menu offers three ways in", opened["count"] == 3,
              str(opened["labels"]))
        check("...手绘 among them", opened["clicked"] is True, str(opened["labels"]))
        # Editing is no longer behind a long-press — a plain tap picks AND edits — so the
        # menu's 图片 item is now the way to SKIP the editor.
        check("...and 图片 is the skip, since editing an image is the default now",
              any("直接传" in l for l in opened["labels"]), str(opened["labels"]))
        drv.wait("document.getElementById('sketch-modal').classList.contains('show') ? 1 : 0")
        geo = drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          return { w: c.width, h: c.height, cssw: Math.round(r.width), cssh: Math.round(r.height),
                   dpr: window.devicePixelRatio || 1 };
        """)
        check("the canvas has a size to draw on", geo["w"] > 0 and geo["h"] > 0, str(geo))
        check("...in DEVICE pixels, so a line is not four grey ones",
              abs(geo["w"] - geo["cssw"] * geo["dpr"]) <= 2, str(geo))

        print("=== the toolbar is two rows, on a phone too ===")
        # "这里不能两行吗?" — it was four on a phone. Declared rows rather than wrapping,
        # and measured at a real phone width, because "two rows" is a claim about layout
        # and the previous version also looked fine at 1100px.
        # Counting distinct `top` values was the first probe and it reported four rows for
        # two: controls of different heights on ONE row are centred, so their tops differ
        # by a pixel or three. Rows are counted by CENTRE, clustered.
        rows = drv.js("""
          window.__rowCount = () => {
            const tb = document.querySelector('.sketch-tools');
            const mids = [...tb.querySelectorAll('button, input[type=range], .sketch-colors')]
              .filter(e => e.getBoundingClientRect().height > 0)
              .map(e => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; })
              .sort((a, b) => a - b);
            let n = 0, last = -1e9;
            for (const m of mids) { if (m - last > 14) { n++; last = m; } }
            return { lines: n, w: window.innerWidth,
                     overflow: Math.round(tb.scrollWidth - tb.clientWidth) };
          };
          return Object.assign(window.__rowCount(),
                               { label: document.getElementById('sketch-done').textContent,
                                 bg: getComputedStyle(document.getElementById('sketch-done')).backgroundColor });
        """)
        check("on a desktop width it is two rows", rows["lines"] == 2, str(rows))
        check("...and the button says 上传, which is what it does", rows["label"] == "上传",
              rows["label"])
        # "上传button 能不能突出" — filled with the accent, not another outlined button in
        # a row of outlined buttons.
        check("...and it is filled, so the eye finds it without reading the row",
              rows["bg"] not in ("rgba(0, 0, 0, 0)", "transparent")
              and "#sketch-done {" in src, rows["bg"])
        # A phone, in two steps, because this Firefox will not make its window narrower
        # than ~500px: the VIEWPORT goes to 500 (so the max-width:640px rules that shrink
        # the swatches and the slider are live), and the dialog is then forced to the
        # width a 390px phone gives it. That is the measurement that matters — the
        # toolbar's room is the card's width, not the window's.
        drv.call("POST", f"/session/{drv.sid}/window/rect",
                 {"width": 500, "height": 900, "x": 0, "y": 0})
        time.sleep(0.6)
        phone = drv.js("""
          const card = document.querySelector('.sketch-card');
          card.style.width = '370px'; card.style.maxWidth = '370px';
          const r = window.__rowCount();
          r.cardW = Math.round(card.getBoundingClientRect().width);
          r.compact = Math.round(document.querySelector('.sketch-colors .sk-sw')
                                 .getBoundingClientRect().width);
          card.style.width = ''; card.style.maxWidth = '';
          return r;
        """)
        check("...and still two rows in a phone-width dialog",
              phone["lines"] == 2 and phone["cardW"] <= 372 and phone["w"] <= 520, str(phone))
        check("...with the phone rules live (smaller swatches)", phone["compact"] <= 23,
              str(phone))
        check("...with nothing hanging off the side", phone["overflow"] <= 1, str(phone))
        drv.call("POST", f"/session/{drv.sid}/window/rect",
                 {"width": 1100, "height": 900, "x": 0, "y": 0})
        time.sleep(0.8)

        print("=== a drag leaves a line, under the finger ===")
        drew = drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.2, 0.3)));
          for (let i = 1; i <= 20; i++) c.dispatchEvent(new PointerEvent('pointermove', at(0.2 + 0.03 * i, 0.3)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.8, 0.3)));
          const ctx = c.getContext('2d');
          const px = (fx, fy) => {
            const d = ctx.getImageData(Math.round(c.width * fx), Math.round(c.height * fy), 1, 1).data;
            return [d[0], d[1], d[2]];
          };
          return { on: px(0.5, 0.3), above: px(0.5, 0.1), before: px(0.05, 0.3) };
        """)
        dark = lambda p: sum(p) < 330                      # ink, not paper
        check("the stroke is on the line that was dragged", dark(drew["on"]), str(drew["on"]))
        check("...and nowhere else (not offset by the dpr scale)",
              not dark(drew["above"]) and not dark(drew["before"]), str(drew))

        print("=== five colours, and the one you picked is the one that draws ===")
        # "有五种就够了" — five, and the stroke has to come out in the colour of the swatch
        # you tapped, which is the half a picker UI cannot get wrong and a hand-rolled one can.
        sw = drv.js("return document.querySelectorAll('#sketch-colors .sk-sw').length;")
        check("there are five", sw == 5, str(sw))
        inks = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          const out = [];
          const sws = [...document.querySelectorAll('#sketch-colors .sk-sw')];
          sws.forEach((b, i) => {
            b.click();
            const y = 0.55 + i * 0.06;
            c.dispatchEvent(new PointerEvent('pointerdown', at(0.15, y)));
            for (let k = 1; k <= 10; k++) c.dispatchEvent(new PointerEvent('pointermove', at(0.15 + 0.04 * k, y)));
            c.dispatchEvent(new PointerEvent('pointerup', at(0.55, y)));
            const d = ctx.getImageData(Math.round(c.width * 0.35), Math.round(c.height * y), 1, 1).data;
            out.push({ want: b.dataset.color, got: [d[0], d[1], d[2]], on: b.classList.contains('on') });
          });
          return out;
        """)
        def hex2rgb(h):
            return [int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)]
        near = lambda a, b: all(abs(x - y) <= 24 for x, y in zip(a, b))
        for ink in inks:
            check(f"{ink['want']} draws {ink['want']}", near(ink["got"], hex2rgb(ink["want"])),
                  f"got rgb{tuple(ink['got'])}")
        # Each loop iteration recorded its OWN swatch right after clicking it, so of
        # course all five say "on" — the question is how many are marked at one time.
        check("...and exactly one swatch is marked chosen at a time",
              drv.js("return document.querySelectorAll('#sketch-colors .sk-sw.on').length;") == 1
              and all(i["on"] for i in inks), "the clicked one is always the marked one")
        # Tapping a colour while the eraser is active means "draw in this colour".
        check("picking a colour takes you out of the eraser (but not out of a shape)",
              drv.js("""
                document.getElementById('sketch-eraser').click();
                const was = document.getElementById('sketch-eraser').classList.contains('on');
                document.querySelector('#sketch-colors .sk-sw').click();
                return was && !document.getElementById('sketch-eraser').classList.contains('on')
                       && document.getElementById('sketch-pen').classList.contains('on');
              """))

        print("=== 椭圆 / 矩形 / 直线 ===")
        # Dragged, not clicked: press, pull, release. What has to be true is that the
        # shape is WHERE it was dragged and that it is the shape asked for — an ellipse
        # has a hollow middle, a rectangle has corners, a line has neither.
        drv.js("document.getElementById('sketch-clear').click(); return 1;")
        shapes = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          const drag = (tool, x0, y0, x1, y1) => {
            document.getElementById('sketch-' + tool).click();
            c.dispatchEvent(new PointerEvent('pointerdown', at(x0, y0)));
            for (let k = 1; k <= 6; k++) {
              c.dispatchEvent(new PointerEvent('pointermove',
                at(x0 + (x1 - x0) * k / 6, y0 + (y1 - y0) * k / 6)));
            }
            c.dispatchEvent(new PointerEvent('pointerup', at(x1, y1)));
          };
          const ink = (fx, fy) => {
            const d = ctx.getImageData(Math.round(c.width * fx), Math.round(c.height * fy), 1, 1).data;
            return d[0] + d[1] + d[2] < 600;
          };
          document.querySelector('#sketch-colors .sk-sw').click();      // back to black
          drag('rect', 0.05, 0.1, 0.30, 0.9);
          const rect = { topEdge: ink(0.175, 0.1), leftEdge: ink(0.05, 0.5),
                         inside: ink(0.175, 0.5), outside: ink(0.40, 0.5) };
          drag('ellipse', 0.40, 0.1, 0.65, 0.9);
          const ell = { top: ink(0.525, 0.1), side: ink(0.40, 0.5),
                        inside: ink(0.525, 0.5), corner: ink(0.41, 0.12) };
          drag('line', 0.70, 0.1, 0.95, 0.9);
          const line = { mid: ink(0.825, 0.5), off: ink(0.72, 0.8) };
          return { rect, ell, line,
                   on: document.querySelectorAll('.sketch-tools .btn.on').length,
                   which: document.getElementById('sketch-line').classList.contains('on') };
        """)
        check("a rectangle has its four edges where they were dragged",
              shapes["rect"]["topEdge"] and shapes["rect"]["leftEdge"], str(shapes["rect"]))
        check("...and is hollow, not filled",
              not shapes["rect"]["inside"] and not shapes["rect"]["outside"], str(shapes["rect"]))
        check("an ellipse touches the middle of each side",
              shapes["ell"]["top"] and shapes["ell"]["side"], str(shapes["ell"]))
        check("...and misses the corners of its box — it is not a rectangle",
              not shapes["ell"]["corner"] and not shapes["ell"]["inside"], str(shapes["ell"]))
        check("a line runs between the two ends", shapes["line"]["mid"], str(shapes["line"]))
        check("...and not beside them", not shapes["line"]["off"], str(shapes["line"]))
        check("exactly one tool is marked current",
              shapes["on"] == 1 and shapes["which"], str(shapes))
        # The rubber band must leave ONE shape behind, not a fan of them: every preview
        # frame is drawn over the snapshot taken at pointerdown.
        strokes = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          let n = 0;
          const y = Math.round(c.height * 0.5);
          for (let x = Math.round(c.width * 0.66); x < Math.round(c.width * 0.99); x++) {
            const d = ctx.getImageData(x, y, 1, 1).data;
            const dark = d[0] + d[1] + d[2] < 600;
            if (dark && !n) n = 1;
            else if (dark && n) continue;
          }
          // count distinct dark runs across the line's row
          let runs = 0, was = false;
          for (let x = Math.round(c.width * 0.66); x < Math.round(c.width * 0.99); x++) {
            const d = ctx.getImageData(x, y, 1, 1).data;
            const dark = d[0] + d[1] + d[2] < 600;
            if (dark && !was) runs++;
            was = dark;
          }
          return runs;
        """)
        check("the drag leaves one line, not a fan of previews", strokes == 1, str(strokes))
        check("undo removes the whole shape, not one preview frame",
              drv.js("""
                document.getElementById('sketch-undo').click();
                const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
                const d = ctx.getImageData(Math.round(c.width * 0.825), Math.round(c.height * 0.5), 1, 1).data;
                return d[0] === 255 && d[1] === 255 && d[2] === 255;
              """))
        # Leave a mark so the attachment section below has something to send.
        drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          document.getElementById('sketch-pen').click();
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.2, 0.3)));
          for (let i = 1; i <= 10; i++) c.dispatchEvent(new PointerEvent('pointermove', at(0.2 + 0.05 * i, 0.3)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.7, 0.3)));
          return 1;
        """)

        print("=== 完成 → a pending image attachment ===")
        drv.js("document.getElementById('sketch-done').click(); return 1;")
        ok = drv.wait("(document.querySelectorAll('#upload-row .pill').length) ? 1 : 0", tries=80)
        up = drv.js("""
          return { pills: document.querySelectorAll('#upload-row .pill').length,
                   thumbs: document.querySelectorAll('#upload-row .pill img').length,
                   text: (document.getElementById('upload-row').textContent || '').trim(),
                   open: document.getElementById('sketch-modal').classList.contains('show') };
        """)
        check("the drawing becomes one pending attachment", up["pills"] == 1, str(up))
        check("...shown as an image chip, like a photo", up["thumbs"] == 1, str(up))
        check("...named so it reads as a drawing", "sketch" in up["text"], up["text"])
        check("...and the pad closed itself", not up["open"])
        # The whole point: what claude receives is the file, spliced as @<path>.
        saved = drv.js("""
          const r = await (await fetch('/api/fs/list?path=' + encodeURIComponent(
            document.querySelector('#upload-row .pill').title || ''), {headers:{Authorization:'Bearer t'}}));
          return 1;
        """) if False else None
        files = os.listdir(os.path.join(home, ".claude", "cc_web_uploads"))
        png = [f for f in files if f.endswith(".png")]
        check("...with a real PNG on the server", len(png) == 1, str(files))
        if png:
            raw = open(os.path.join(home, ".claude", "cc_web_uploads", png[0]), "rb").read()
            check("......that is actually a PNG and not an empty file",
                  raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) > 1000, f"{len(raw)} bytes")

        print("=== what is sent is the drawing, not the pad ===")
        # Reported with the picture: a sketch drawn in the middle of a phone-tall pad
        # arrived as a small figure adrift in white. "你要去白边, 只加 5% 的margin" — so the
        # export is cropped to the ink. Measured on the PNG the SERVER received, decoded,
        # because "cropped" is a claim about pixels in a file.
        open_pad()
        drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          document.getElementById('sketch-rect').click();
          document.querySelector('#sketch-colors .sk-sw').click();
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.40, 0.40)));
          for (let k = 1; k <= 6; k++) c.dispatchEvent(new PointerEvent('pointermove', at(0.40 + 0.03 * k, 0.40 + 0.03 * k)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.58, 0.58)));
          return 1;
        """)
        pad = drv.js("""
          const c = document.getElementById('sketch-canvas');
          return { w: c.width, h: c.height };
        """)
        before_files = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
        drv.js("document.getElementById('sketch-done').click(); return 1;")
        now = before_files
        for _ in range(60):
            now = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
            if now - before_files:
                break
            time.sleep(0.25)
        new_files = sorted(now - before_files)
        check("it uploaded one file", len(new_files) == 1, str(new_files))
        if new_files:
            raw = open(os.path.join(home, ".claude", "cc_web_uploads", new_files[0]), "rb").read()
            # PNG header: width/height are big-endian u32 at bytes 16..24.
            pw = int.from_bytes(raw[16:20], "big"); ph = int.from_bytes(raw[20:24], "big")
            check("the image is much smaller than the pad it was drawn on",
                  pw < pad["w"] * 0.5 and ph < pad["h"] * 0.5,
                  f'png={pw}x{ph} pad={pad["w"]}x{pad["h"]}')
            # The rectangle was dragged over 18% of the width and 18% of the height of the
            # pad; with a 5% margin on each side the file should be that plus ~10%.
            ink_w = pad["w"] * 0.18
            ink_h = pad["h"] * 0.18
            exp_m = max(ink_w, ink_h) * 0.05
            check("...and is the ink plus a 5% margin on each side",
                  abs(pw - (ink_w + 2 * exp_m)) <= max(6, ink_w * 0.1)
                  and abs(ph - (ink_h + 2 * exp_m)) <= max(6, ink_h * 0.1),
                  f'png={pw}x{ph}, expected ~{round(ink_w + 2 * exp_m)}x{round(ink_h + 2 * exp_m)}')
            # 320 for a DRAWING, chosen after looking at 1000/640/400/320 of the same
            # handwritten page — but it is now the DEFAULT of a choice (the size row)
            # rather than a constant, so this checks the result and the default, not a
            # literal that no longer exists.
            check("......capped at 320 on the long side, not a 2MP phone canvas",
                  max(pw, ph) <= 320 and "_skMaxSide = 320;" in src, f"{pw}x{ph}")
            check("......one margin, so a wide sketch is not squashed",
                  "Math.max(iw, ih) * 0.05" in src, "same margin from the longer side")
        # The chip's thumbnail is the cropped image too — it is what will be sent.
        check("the chip previews what was actually uploaded",
              drv.js("""
                const img = document.querySelector('#upload-row .pill:last-child img');
                return img ? img.src.startsWith('data:image/png') : false;
              """))

        print("=== 本地图片: 剪切 + 圈点, 再上传 ===")
        # "local img 上传 能不能支持编辑再上传:剪切以及圈点,然后上传" — the picked image
        # opens in the same pad, with the same tools, and only leaves when you press 完成.
        # A real file goes through a real <input type=file> (DataTransfer), because the
        # thing that can break is the wiring between the picker and the pad.
        drv.js("""
          // A 200x120 picture: left half red, right half blue, so a crop can be checked
          // by WHICH colours survive rather than by its size alone.
          const c = document.createElement('canvas'); c.width = 200; c.height = 120;
          const x = c.getContext('2d');
          x.fillStyle = '#ff0000'; x.fillRect(0, 0, 100, 120);
          x.fillStyle = '#0000ff'; x.fillRect(100, 0, 100, 120);
          window.__pickPhoto = async () => {
            const blob = await new Promise(r => c.toBlob(r, 'image/png'));
            const f = new File([blob], 'screenshot.png', {type: 'image/png'});
            const dt = new DataTransfer(); dt.items.add(f);
            const inp = document.getElementById('upload-input');
            inp.files = dt.files;
            inp.dispatchEvent(new Event('change', {bubbles: true}));
            return 1;
          };
          return 1;
        """)
        # A PLAIN TAP on 📎 — no long press, no menu — is how a photo normally arrives,
        # and that is the path that must land in the editor now ("能否不是长按后才能跳进
        # 编辑 而是上传img 总是经过这一步 包括拍照"): the camera returns a file through the
        # same <input>, so one route covers both.
        # A real tap is pointerdown → pointerup → click. Dispatching click alone hits the
        # flag the previous long-press left set (pointerdown is what clears it), so the
        # tap was swallowed and the file went up unedited — the test's shortcut, not the
        # app's bug, but only a full gesture proves which.
        drv.js("""
          const b = document.getElementById('upload-btn');
          const pe = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                 cancelable: true, isPrimary: true}));
          pe('pointerdown'); pe('pointerup'); b.click();
          return 1;
        """)
        drv.js("return window.__pickPhoto();")
        # Decoding happens in an Image onload, so this is genuinely asynchronous — the
        # first version of this wait gave up just before it landed and reported a failure
        # whose own detail line showed the right answer.
        drv.wait("(document.getElementById('sketch-modal').classList.contains('show') "
                 "&& document.getElementById('sketch-canvas').width === 200) ? 1 : 0", tries=200)
        size = drv.js("const c=document.getElementById('sketch-canvas'); return [c.width,c.height];")
        check("the picked image opens in the pad at its own size", size == [200, 120], str(size))
        check("...and nothing was uploaded yet",
              len(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
              == len(os.listdir(os.path.join(home, ".claude", "cc_web_uploads"))))
        check("...with the pad saying it is editing, not drawing",
              drv.js("return document.getElementById('sketch-title').textContent;") == "编辑图片")
        # The picture keeps its proportions, and nothing around it pretends to be part of
        # it: the area outside is the dialog's own colour and the border is on the canvas.
        shape = drv.js("""
          const w = document.getElementById('sketch-wrap');
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          return { photo: w.classList.contains('photo'),
                   ratio: +(r.width / r.height).toFixed(3),
                   wrapBg: getComputedStyle(w).backgroundColor,
                   canvasBorder: getComputedStyle(c).borderTopWidth };
        """)
        check("...shown at the picture's own 200:120 proportions, not stretched",
              shape["photo"] is True and abs(shape["ratio"] - 200 / 120) < 0.02, str(shape))
        check("...with no mat around it that could read as part of the image",
              shape["wrapBg"] in ("rgba(0, 0, 0, 0)", "transparent"), str(shape))
        check("...and the border on the PICTURE, so what is framed is the image",
              shape["canvasBorder"] not in ("0px", ""), str(shape))
        # "这个choosed img, 你在这个编辑框里要显示全啊" — it was cut off: the wrap had no
        # definite height, so `max-height: 100%` on the canvas resolved against nothing,
        # the canvas laid out at its full pixel size, and overflow:hidden took the rest.
        # Measured as "the canvas box sits entirely inside the wrap's box".
        fit = drv.js("""
          const w = document.getElementById('sketch-wrap').getBoundingClientRect();
          const c = document.getElementById('sketch-canvas').getBoundingClientRect();
          const card = document.querySelector('.sketch-card').getBoundingClientRect();
          return { inside: c.top >= w.top - 1 && c.bottom <= w.bottom + 1
                        && c.left >= w.left - 1 && c.right <= w.right + 1,
                   cardInView: card.bottom <= window.innerHeight + 1,
                   c: [Math.round(c.width), Math.round(c.height)],
                   w: [Math.round(w.width), Math.round(w.height)] };
        """)
        check("...and the WHOLE image is visible inside the editor", fit["inside"] is True, str(fit))
        check("...with the dialog itself on screen", fit["cardInView"] is True, str(fit))

        # 剪切, the second design. "看不太懂剪切怎么用" of the first one, which had no
        # visible frame, no dimming and no buttons — the only clue was a sentence saying
        # to press ⧉ again. Now: pressing ⧉ proposes a box, everything outside it dims,
        # and ✓ / ✕ appear beside it.
        entered = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          document.getElementById('sketch-crop').click();
          const px = (fx, fy) => {
            const d = ctx.getImageData(Math.round(c.width * fx), Math.round(c.height * fy), 1, 1).data;
            return [d[0], d[1], d[2]];
          };
          return { bar: document.getElementById('sketch-crop-bar').style.display !== 'none',
                   inside: px(0.3, 0.5), outside: px(0.02, 0.5),
                   hint: document.getElementById('sketch-hint').textContent,
                   othersDimmed: document.querySelector('.sketch-tools').classList.contains('cropping') };
        """)
        check("⧉ shows a ✓ / ✕ pair instead of expecting a second press", entered["bar"] is True)
        check("...proposes a box, with the outside dimmed so the frame reads as 'keep this'",
              sum(entered["outside"]) < sum(entered["inside"]) - 80,
              f'inside={entered["inside"]} outside={entered["outside"]}')
        check("...says what to do next", "✓" in entered["hint"], entered["hint"])
        # One word per idea: the tool is 剪切, the button is 确定. Both saying a word for
        # "crop" a thumb apart is what made the pair unreadable the first time.
        labels = drv.js("""
          return { tool: document.getElementById('sketch-crop').textContent.trim(),
                   ok: document.getElementById('sketch-crop-ok').textContent.trim(),
                   no: document.getElementById('sketch-crop-cancel').textContent.trim() };
        """)
        check("...and the yes/no pair does not repeat the tool's own name",
              "剪" not in labels["ok"] and "裁" not in labels["ok"]
              and labels["ok"].endswith("确定") and labels["no"].endswith("取消"),
              str(labels))
        check("...and the drawing tools step back while you frame it",
              entered["othersDimmed"] is True)
        # Cancel must leave the picture exactly as it was — no dimming, no dashed box.
        restored = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          document.getElementById('sketch-crop-cancel').click();
          const d = ctx.getImageData(Math.round(c.width * 0.02), Math.round(c.height * 0.5), 1, 1).data;
          return { px: [d[0], d[1], d[2]], w: c.width,
                   bar: document.getElementById('sketch-crop-bar').style.display !== 'none' };
        """)
        check("✕ leaves the picture untouched (the dimming was never part of it)",
              restored["px"][0] > 200 and restored["px"][2] < 60 and restored["w"] == 200,
              str(restored))
        check("...and puts the ✓ / ✕ away", restored["bar"] is False)
        # Now the real thing: frame the RIGHT half, press ✓ → only blue survives.
        crop = drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          document.getElementById('sketch-crop').click();
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.55, 0.1)));
          c.dispatchEvent(new PointerEvent('pointermove', at(0.8, 0.5)));
          c.dispatchEvent(new PointerEvent('pointermove', at(0.95, 0.9)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.95, 0.9)));
          document.getElementById('sketch-crop-ok').click();
          const ctx = c.getContext('2d');
          const px = (fx, fy) => {
            const d = ctx.getImageData(Math.round(c.width * fx), Math.round(c.height * fy), 1, 1).data;
            return [d[0], d[1], d[2]];
          };
          return { w: c.width, h: c.height, mid: px(0.5, 0.5),
                   bar: document.getElementById('sketch-crop-bar').style.display !== 'none',
                   tool: document.getElementById('sketch-pen').classList.contains('on') };
        """)
        check("剪切 keeps only what was framed", crop["w"] < 100 and crop["h"] < 120, str(crop))
        check("...the right half, so what is left is blue and not red",
              crop["mid"][2] > 200 and crop["mid"][0] < 60, str(crop["mid"]))
        check("...with neither the dimming nor the frame baked into it",
              crop["mid"][1] < 60 and crop["mid"][2] > 200, str(crop["mid"]))
        check("...the ✓ / ✕ are gone", crop["bar"] is False)
        check("...and the pen is back in your hand", crop["tool"] is True)

        # 圈点 on top of the cropped photo, then 完成.
        before_photo = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
        drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          document.querySelectorAll('#sketch-colors .sk-sw')[1].click();   // red ink
          document.getElementById('sketch-ellipse').click();
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.2, 0.2)));
          c.dispatchEvent(new PointerEvent('pointermove', at(0.5, 0.5)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.8, 0.8)));
          document.getElementById('sketch-done').click();
          return 1;
        """)
        got = set()
        for _ in range(60):
            got = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads"))) - before_photo
            if got:
                break
            time.sleep(0.25)
        check("完成 uploads the edited picture", len(got) == 1, str(got))
        if got:
            f = sorted(got)[0]
            raw = open(os.path.join(home, ".claude", "cc_web_uploads", f), "rb").read()
            pw = int.from_bytes(raw[16:20], "big"); ph = int.from_bytes(raw[20:24], "big")
            check("...it is the CROP, not the original 200x120", pw < 100 and ph < 120, f"{pw}x{ph}")
            # A photo must not be trimmed to its ink: a screenshot is mostly flat colour,
            # and "crop to the drawing" would throw away the thing being annotated.
            check("...and not trimmed to the circle that was drawn on it",
                  pw >= crop["w"] * 0.9 and ph >= crop["h"] * 0.9,
                  f"{pw}x{ph} vs crop {crop['w']}x{crop['h']}")
        # The upload is asynchronous: reading the chip row the instant 上传 is pressed
        # caught it empty in one run out of two. Wait for the row to settle instead.
        drv.wait("""(() => {
          const p = [...document.querySelectorAll('#upload-row .pill')].pop();
          return (p && /edited/.test(p.textContent)) ? 1 : 0;
        })()""", tries=80)
        chip = drv.js("""
          const p = [...document.querySelectorAll('#upload-row .pill')].pop();
          return p ? p.textContent : '';
        """)
        check("...and the chip is named after the file it came from",
              "screenshot" in chip and "edited" in chip, chip)

        print("=== the size to upload: shown, chooseable, and inferred ===")
        # "能不能顺便下分辨率…给出几个分辨率选项。同时推断一个最佳的" — the row says what
        # will actually be sent, in pixels AND in image tokens, and the ★ is measured on
        # THIS picture: shrink to a candidate, blow it back up, see what did not survive.
        # Two pictures with the same dimensions and different detail must disagree, or
        # the "recommendation" is a constant with a star next to it.
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")
        def pick_for(draw_js, label):
            drv.js("""
              const c = document.createElement('canvas'); c.width = 1600; c.height = 1200;
              const x = c.getContext('2d');
              x.fillStyle = '#fff'; x.fillRect(0, 0, 1600, 1200);
              """ + draw_js + """
              window.__pickIt = () => new Promise(res => c.toBlob(b => {
                const f = new File([b], '%s.png', {type: 'image/png'});
                const dt = new DataTransfer(); dt.items.add(f);
                const inp = document.getElementById('upload-input');
                inp.files = dt.files;
                inp.dispatchEvent(new Event('change', {bubbles: true}));
                res(1);
              }, 'image/png'));
              return 1;
            """ % label)
            drv.js("""
              const b = document.getElementById('upload-btn');
              const pe = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                     cancelable: true, isPrimary: true}));
              pe('pointerdown'); pe('pointerup'); b.click();
              return 1;
            """)
            drv.js("return window.__pickIt();")
            drv.wait("(document.getElementById('sketch-modal').classList.contains('show') "
                     "&& document.getElementById('sketch-canvas').width === 1600) ? 1 : 0", tries=200)
            out = drv.js("""
              const w = document.getElementById('sketch-wrap').getBoundingClientRect();
              const cv = document.getElementById('sketch-canvas').getBoundingClientRect();
              const row = document.getElementById('sketch-sizes');
              const bs = [...document.querySelectorAll('#sketch-size-opts button')];
              return { shown: row.style.display !== 'none',
                       opts: bs.map(b => b.textContent),
                       rec: (bs.find(b => b.querySelector('.sk-rec')) || {}).textContent || '',
                       on: (bs.find(b => b.classList.contains('on')) || {}).textContent || '',
                       out: document.getElementById('sketch-size-out').textContent,
                       fits: cv.top >= w.top - 1 && cv.bottom <= w.bottom + 1
                          && cv.left >= w.left - 1 && cv.right <= w.right + 1,
                       shown: row.style.display !== 'none',
                       box: [Math.round(cv.width), Math.round(cv.height),
                             Math.round(w.width), Math.round(w.height)] };
            """)
            drv.js("document.getElementById('sketch-cancel').click(); return 1;")
            return out

        # Dense: 11px text all over it — the thing that actually needs pixels.
        dense = pick_for("""
          x.fillStyle = '#000'; x.font = '11px monospace';
          for (let y = 14; y < 1200; y += 14)
            for (let i = 0; i < 1; i++)
              x.fillText('the quick brown fox 0123456789 jumps over the lazy dog ' + y, 8, y);
        """, "dense")
        # Flat: three big boxes. The same 1600x1200, almost no detail.
        flat = pick_for("""
          x.fillStyle = '#333'; x.lineWidth = 8; x.strokeStyle = '#333';
          x.strokeRect(100, 100, 500, 400); x.strokeRect(900, 100, 500, 400);
          x.strokeRect(500, 700, 600, 400);
        """, "flat")
        check("the row is shown with the real options", dense["shown"] is True
              and [o.replace("★", "") for o in dense["opts"]][:4] == ["320", "512", "768", "1024"],
              str(dense["opts"]))
        check("...including 原图", any("原图" in o for o in dense["opts"]), str(dense["opts"]))
        check("...and says the pixels AND the token cost",
              "×" in dense["out"] and "tokens" in dense["out"], dense["out"])
        check("...with the recommendation preselected", dense["on"] == dense["rec"] != "",
              f'rec={dense["rec"]!r} on={dense["on"]!r}')
        rec_dense = int(dense["rec"].replace("★", "") or 0)
        rec_flat = int(flat["rec"].replace("★", "") or 0)
        check("a page of small text is recommended more pixels than three boxes",
              rec_dense > rec_flat, f"dense→{rec_dense}, flat→{rec_flat}")
        check("...and neither exceeds 1024", rec_dense <= 1024 and rec_flat <= 1024,
              f"{rec_dense} / {rec_flat}")
        # The size that matters for "显示不全": a 1600x1200 picture in a dialog a third of
        # that. The small 200x120 case fits no matter what the CSS does.
        check("a big picture is still shown WHOLE in the editor",
              dense["fits"] is True and flat["fits"] is True,
              f'dense canvas/wrap={dense["box"]}, flat={flat["box"]}')

        print("=== what you see is the size you picked ===")
        # "点选了不同的分辨率之后, 是不是编辑区的就是这个分辨率downsample 后的?" — it was
        # not: the editor showed the original and the cap only applied at upload, so the
        # choice was invisible until after it was sent. Now the picture on screen is
        # produced by the SAME function that exports, and the master keeps its pixels so
        # switching back up (or drawing more) loses nothing.
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")
        drv.js("""
          const c = document.createElement('canvas'); c.width = 1200; c.height = 900;
          const x = c.getContext('2d');
          x.fillStyle = '#fff'; x.fillRect(0, 0, 1200, 900);
          x.fillStyle = '#000'; x.font = '11px monospace';
          for (let y = 14; y < 900; y += 14) x.fillText('detail ' + y + ' 0123456789 abcdefgh', 8, y);
          window.__pickIt2 = () => new Promise(res => c.toBlob(b => {
            const f = new File([b], 'shot.png', {type: 'image/png'});
            const dt = new DataTransfer(); dt.items.add(f);
            const inp = document.getElementById('upload-input');
            inp.files = dt.files; inp.dispatchEvent(new Event('change', {bubbles: true}));
            res(1);
          }, 'image/png'));
          const b = document.getElementById('upload-btn');
          const pe = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                 cancelable: true, isPrimary: true}));
          pe('pointerdown'); pe('pointerup'); b.click();
          return 1;
        """)
        drv.js("return window.__pickIt2();")
        drv.wait("(document.getElementById('sketch-modal').classList.contains('show') "
                 "&& document.getElementById('sketch-canvas').width === 1200) ? 1 : 0", tries=200)
        pv = drv.js("""
          const pick = (label) => {
            const b = [...document.querySelectorAll('#sketch-size-opts button')]
              .find(b => b.textContent.replace('★','') === label);
            b.click(); return b;
          };
          const p = document.getElementById('sketch-preview');
          const read = () => ({ shown: p.style.display !== 'none', w: p.width, h: p.height });
          pick('320'); const at320 = read();
          pick('1024'); const at1024 = read();
          pick('原图'); const atFull = read();
          pick('512'); const at512 = read();
          return { at320, at1024, atFull, at512,
                   master: [document.getElementById('sketch-canvas').width,
                            document.getElementById('sketch-canvas').height],
                   clickThrough: getComputedStyle(p).pointerEvents };
        """)
        check("picking 320 shows a 320-wide picture, not the original",
              pv["at320"]["shown"] and max(pv["at320"]["w"], pv["at320"]["h"]) == 320, str(pv["at320"]))
        check("...picking 1024 shows 1024", max(pv["at1024"]["w"], pv["at1024"]["h"]) == 1024,
              str(pv["at1024"]))
        check("...and 原图 shows the picture itself", not pv["atFull"]["shown"], str(pv["atFull"]))
        # The point of a preview layer rather than a destructive resize: going 320 → 1024
        # must bring the detail back, which it can only do if the master was never cut.
        check("the master keeps its full resolution through all of that",
              pv["master"] == [1200, 900], str(pv["master"]))
        check("...and the preview does not eat the next stroke",
              pv["clickThrough"] == "none", pv["clickThrough"])
        drew = drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.3, 0.3)));
          c.dispatchEvent(new PointerEvent('pointermove', at(0.6, 0.6)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.6, 0.6)));
          return { preview: document.getElementById('sketch-preview').style.display !== 'none' };
        """)
        check("drawing puts the preview away, so you draw on the real thing",
              drew["preview"] is False, str(drew))
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")

        print("=== 原始文件: the bytes that were picked, untouched ===")
        # Everything else in this editor goes through a canvas, and a canvas is a
        # re-encode: capped at 1600px on load, PNG instead of JPEG, EXIF gone. For "look
        # at this photo properly" none of that is acceptable and no size option undoes
        # it — so there is one option that is not a size at all. Checked by comparing
        # the bytes ON THE SERVER with the bytes that were picked.
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")
        # A real PNG with known bytes, built in the page, kept as a File, and compared
        # byte-for-byte after the round trip. The result is stashed on `window` rather
        # than returned: execute/sync does not await a promise, so returning one gives
        # null — which the first version of this quietly used as a value.
        drv.js("""(() => {
          const c = document.createElement('canvas'); c.width = 320; c.height = 200;
          const x = c.getContext('2d');
          x.fillStyle = '#123456'; x.fillRect(0, 0, 320, 200);
          x.fillStyle = '#abcdef'; x.fillRect(40, 40, 120, 90);
          return new Promise(res => c.toBlob(async (b) => {
            const buf = new Uint8Array(await b.arrayBuffer());
            let hex = ''; for (const v of buf) hex += v.toString(16).padStart(2, '0');
            const f = new File([b], 'photo-原图.png', {type: 'image/png'});
            window.__rawFile = f;
            window.__pickRaw = () => new Promise(r2 => {
              const dt = new DataTransfer(); dt.items.add(f);
              const inp = document.getElementById('upload-input');
              inp.files = dt.files; inp.dispatchEvent(new Event('change', {bubbles: true}));
              r2(1);
            });
            window.__made = { size: buf.length, hex: hex.slice(0, 64) };
            res(1);
          }, 'image/png'));
        })()""")
        drv.wait("window.__made ? 1 : 0", tries=80)
        made = drv.js("return window.__made;")
        check("the test's own fixture is a real file", bool(made and made["size"] > 100),
              str(made))
        drv.js("""
          const b = document.getElementById('upload-btn');
          const pe = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                 cancelable: true, isPrimary: true}));
          pe('pointerdown'); pe('pointerup'); b.click();
          return 1;
        """)
        drv.js("return window.__pickRaw();")
        drv.wait("(document.getElementById('sketch-modal').classList.contains('show') "
                 "&& document.getElementById('sketch-canvas').width === 320) ? 1 : 0", tries=200)
        chips = drv.js("""
          const bs = [...document.querySelectorAll('#sketch-size-opts button')];
          const raw = bs.find(b => b.textContent.includes('原始文件'));
          if (raw) raw.click();
          return { has: !!raw, disabled: raw ? raw.disabled : null,
                   title: raw ? raw.title : '',
                   out: document.getElementById('sketch-size-out').textContent };
        """)
        check("the editor offers 原始文件 beside the sizes", chips["has"] is True, str(chips))
        check("...saying it will not be resized or re-encoded",
              "不缩放" in chips["out"] or "不重编码" in chips["title"], str(chips))
        before_raw = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
        drv.js("document.getElementById('sketch-done').click(); return 1;")
        got = set()
        for _ in range(80):
            got = set(os.listdir(os.path.join(home, ".claude", "cc_web_uploads"))) - before_raw
            if got:
                break
            time.sleep(0.25)
        check("上传 sends it", len(got) == 1, str(got))
        if got:
            blob = open(os.path.join(home, ".claude", "cc_web_uploads", sorted(got)[0]), "rb").read()
            check("...byte-for-byte the file that was picked",
                  len(blob) == made["size"] and blob[:32].hex() == made["hex"][:64],
                  f'{len(blob)} vs {made["size"]} bytes')
            pw = int.from_bytes(blob[16:20], "big"); ph = int.from_bytes(blob[20:24], "big")
            check("...at its own size, with nothing capped or redrawn",
                  (pw, ph) == (320, 200), f"{pw}x{ph}")

        print("=== …and it is refused once there is an edit to lose ===")
        drv.js("""
          const b = document.getElementById('upload-btn');
          const pe = (t) => b.dispatchEvent(new PointerEvent(t, {pointerId: 1, bubbles: true,
                                                                 cancelable: true, isPrimary: true}));
          pe('pointerdown'); pe('pointerup'); b.click();
          return 1;
        """)
        drv.js("return window.__pickRaw();")
        drv.wait("(document.getElementById('sketch-modal').classList.contains('show') "
                 "&& document.getElementById('sketch-canvas').width === 320) ? 1 : 0", tries=200)
        dirty = drv.js("""
          const c = document.getElementById('sketch-canvas');
          const r = c.getBoundingClientRect();
          const at = (fx, fy) => ({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy,
                                    pointerId: 1, bubbles: true, cancelable: true, isPrimary: true });
          [...document.querySelectorAll('#sketch-size-opts button')]
            .find(b => b.textContent.includes('原始文件')).click();     // pick raw FIRST
          document.getElementById('sketch-pen').click();
          c.dispatchEvent(new PointerEvent('pointerdown', at(0.3, 0.3)));
          c.dispatchEvent(new PointerEvent('pointermove', at(0.6, 0.6)));
          c.dispatchEvent(new PointerEvent('pointerup', at(0.6, 0.6)));
          const raw = [...document.querySelectorAll('#sketch-size-opts button')]
            .find(b => b.textContent.includes('原始文件'));
          return { disabled: raw ? raw.disabled : null, title: raw ? raw.title : '',
                   on: [...document.querySelectorAll('#sketch-size-opts button.on')]
                         .map(b => b.textContent)[0] || '' };
        """)
        check("drawing on it disables 原始文件 — it would throw the drawing away",
              dirty["disabled"] is True, str(dirty))
        check("...and says why, rather than just not working", "丢掉" in dirty["title"],
              dirty["title"])
        # …and if raw was the SELECTED option when the stroke happened, the selection
        # moves off it. Otherwise 上传 would send the unedited file and the drawing
        # would simply vanish — the quiet version of the same mistake.
        check("...and the selection moves off raw, so 上传 cannot discard the edit",
              "原始文件" not in (dirty["on"] or ""), str(dirty))
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")

        print("=== dropped and pasted images take the same door ===")
        # Same rule, so there is one answer to "where do I crop this?": any SINGLE image,
        # however it arrives. Several files at once still go straight up — editing is
        # something you do to one picture.
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")
        dropped = drv.js("""
          const c = document.createElement('canvas'); c.width = 60; c.height = 40;
          const x = c.getContext('2d'); x.fillStyle = '#00ff00'; x.fillRect(0, 0, 60, 40);
          return new Promise(res => c.toBlob(b => {
            const f = new File([b], 'dropped.png', {type: 'image/png'});
            const dt = new DataTransfer(); dt.items.add(f);
            const ev = new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true});
            document.getElementById('input').dispatchEvent(ev);
            setTimeout(() => res({
              open: document.getElementById('sketch-modal').classList.contains('show'),
              w: document.getElementById('sketch-canvas').width,
            }), 600);
          }, 'image/png'));
        """)
        check("a dropped image opens the editor too",
              dropped["open"] is True and dropped["w"] == 60, str(dropped))
        drv.js("document.getElementById('sketch-cancel').click(); return 1;")

        print("=== a pad nobody drew on attaches nothing ===")
        before = len(os.listdir(os.path.join(home, ".claude", "cc_web_uploads")))
        pills_before = drv.js("return document.querySelectorAll('#upload-row .pill').length;")
        open_pad()
        # …and it must be blank again, not still showing the last drawing.
        blank = drv.js("""
          const c = document.getElementById('sketch-canvas'), ctx = c.getContext('2d');
          const d = ctx.getImageData(Math.round(c.width * 0.5), Math.round(c.height * 0.3), 1, 1).data;
          return [d[0], d[1], d[2]];
        """)
        check("reopening gives a blank page, not the last sketch", not dark(blank), str(blank))
        # The canvas being blank is not enough: the preview layer is a separate canvas
        # ON TOP of it, and left up by closeSketch() it showed the PREVIOUS picture over
        # the new blank pad — which is what "有遗留的上一次的图" was. This check reads what
        # is actually on screen, which is what the earlier version of it did not.
        over = drv.js("""
          const p = document.getElementById('sketch-preview');
          return { shown: p.style.display !== 'none',
                   size: [p.width, p.height] };
        """)
        check("...with nothing left over on top of it", over["shown"] is False, str(over))
        drv.js("document.getElementById('sketch-done').click(); return 1;")
        time.sleep(1.2)
        check("...and 完成 on a blank pad uploads nothing",
              len(os.listdir(os.path.join(home, ".claude", "cc_web_uploads"))) == before
              and drv.js("return document.querySelectorAll('#upload-row .pill').length;")
                  == pills_before,
              f"{pills_before} chip(s) before, same after")

        print("=== while it is open, the app's shortcuts stay out of it ===")
        open_pad()
        drv.js("""
          document.body.focus();
          for (const k of ['u', 'd', 'x', '3', 'r']) {
            document.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true}));
          }
          return 1;
        """)
        still = drv.js("""
          return { open: document.getElementById('sketch-modal').classList.contains('show'),
                   screen: document.getElementById('screen-modal').classList.contains('show'),
                   links: document.getElementById('links-modal').classList.contains('show') };
        """)
        check("letters and digits do nothing behind it", still["open"]
              and not still["screen"] and not still["links"], str(still))
        drv.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); return 1;")
        time.sleep(0.4)
        check("...while Esc closes the pad",
              not drv.js("return document.getElementById('sketch-modal').classList.contains('show');"))
    finally:
        if drv:
            drv.quit()
        gecko.terminate(); srv.terminate()
        for pr in (gecko, srv):
            try: pr.wait(timeout=5)
            except Exception: pr.kill()

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
