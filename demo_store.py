"""Folder-based demo loading, nearest selection and local receipt archives.

No hardware initialisation, AI calls or network retrieval during replay.
"""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import html
import re
import shutil
import tempfile
from html.parser import HTMLParser
from urllib.parse import quote, urlparse

from PIL import Image

DIALS = ("soft_power", "overton", "semantic_delta")


class _OutputText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.parts = 0, []

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            if self.depth:
                self.depth += 1
            elif "sentence" in dict(attrs).get("class", "").split():
                self.depth = 1
        elif tag == "br" and self.depth:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "div" and self.depth:
            self.depth -= 1

    def handle_data(self, text):
        if self.depth:
            self.parts.append(text)


def dial_value(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Dial value must be finite")
    return max(0.0, min(1.0, value))


def _asset(folder, name):
    if not isinstance(name, str) or not name:
        raise ValueError("Missing asset filename")
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or path.is_symlink():
        raise ValueError("Assets must be files directly inside their demo folder")
    if not path.is_file():
        raise ValueError(f"Missing asset: {name}")
    return path.read_bytes()


def load_catalog(directory):
    """Reload folders each crank. Invalid/disabled records cannot be selected."""
    records, errors = [], []
    directory = Path(directory)
    for path in sorted(directory.glob("*/demo.json")):
        if path.parent.name.startswith((".", "_")):
            continue
        try:
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError("Demo folders must not be symlinks")
            d = json.loads(path.read_text(encoding="utf-8"))
            if d.get("enabled") is False:
                continue
            if d.get("enabled") is not True:
                raise ValueError("enabled must be true or false")
            if not re.fullmatch(r"[A-Za-z0-9_-]+", d.get("id", "")) or d["id"] != path.parent.name:
                raise ValueError("id must match the folder name (letters, numbers, _ or -)")
            if type(d.get("content_filter")) is not int or d["content_filter"] not in (1, 2, 3):
                raise ValueError("content_filter must be 1, 2 or 3")
            if type(d.get("usb_required")) is not bool:
                raise ValueError("usb_required must be true or false")
            if d["usb_required"]:
                # Old USB01 recordings predate slot metadata and belong to USB1.
                d["usb_slot"] = d.get("usb_slot", "USB1")
                if d["usb_slot"] not in {"USB1", "USB2", "USB3", "USB4", "USB5"}:
                    raise ValueError("usb_slot must name USB1 through USB5")
            elif d.get("usb_slot") is not None:
                raise ValueError("usb_slot needs usb_required=true")
            for key in ("text", "country", "topic", "image_title"):
                if not isinstance(d.get(key), str) or not d[key].strip():
                    raise ValueError(f"Missing/non-text {key}")
            if (type(d.get("estimated_token_count")) is not int
                    or not 1 <= d["estimated_token_count"] <= 1_000_000):
                raise ValueError("estimated_token_count must be a positive whole number")
            if not isinstance(d.get("dials"), dict):
                raise ValueError("Missing dials")
            d["dials"] = {key: dial_value(d["dials"][key]) for key in DIALS}
            if len({d[k] for k in ("image", "thermal_image", "summary")}) != 3:
                raise ValueError("Original image, thermal image and summary need distinct filenames")
            assets = {key: _asset(path.parent, d[key]) for key in ("image", "thermal_image", "summary")}
            for key in ("image", "thermal_image"):
                with Image.open(io.BytesIO(assets[key])) as picture:
                    picture.verify()
            page = assets["summary"].decode("utf-8")
            if not page.strip() or "<html" not in page.lower():
                raise ValueError("Summary must be a nonempty HTML page")
            output = _OutputText()
            output.feed(page)
            if "".join(output.parts).strip() != d["text"].strip():
                raise ValueError("Receipt text does not match the summary's output; update both together")
            # The supplied pages use relative assets; archiving retains these names.
            image_refs = re.findall(r'<img\b[^>]*\bsrc=["\']([^"\']+)', page, re.I)
            if d["image"] not in image_refs or any(ref not in (d["image"], settings_graphic(d)) for ref in image_refs):
                raise ValueError("Summary images must use the local image filename or the saved settings graphic")
            d["_assets"] = assets  # snapshot before removable folders can change
            records.append(d)
        except (OSError, ValueError, TypeError, KeyError) as e:
            errors.append(f"{path.parent.name}: {e}")
    return records, errors


def distance(record, hardware):
    # Equal weights; squaring avoids an unnecessary square root.
    return sum((record["dials"][key] - dial_value(hardware[key])) ** 2 for key in DIALS)


def select_demo(records, hardware, content_filter, usb_slots):
    mapping = {"USB1": "USB01", "USB2": "USB01", "USB3": "USB02", "USB4": "USB02", "USB5": "USB03"}
    if isinstance(usb_slots, bool):
        raise ValueError("run_demo must pass USB slot names, not bool(slots)")
    active = [s for s in usb_slots if s in mapping and dial_value(hardware.get(s.lower(), 0)) > .05]
    chosen = max(active, key=lambda s: hardware.get(s.lower(), 0)) if active else None
    exact = [d for d in records if d["content_filter"] == content_filter and
             (d["id"] == mapping[chosen] if chosen else not d["usb_required"])]
    pool = exact or [d for d in records if d["content_filter"] == 1 and not d["usb_required"]]
    if not pool:
        raise ValueError("No eligible saved demo or green fallback")
    return min(pool, key=lambda d: (distance(d, hardware), d["id"])), not bool(exact)


def archive_demo(record, project_dir, base_url):
    """Create a content-addressed snapshot; printed links survive demo removal."""
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Invalid demo server address")
    digest = hashlib.sha256()
    digest.update(record["id"].encode())
    for key in ("summary", "image", "thermal_image"):
        digest.update(record[key].encode())
        digest.update(record["_assets"][key])
    name = record["id"] + "-" + digest.hexdigest()[:16]
    parent = Path(project_dir) / "summaries" / "demos"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / name
    # Validate existing snapshots before reuse; rebuild any damaged one.
    ready = destination.is_dir() and all(
        (destination / record[key]).is_file()
        and (destination / record[key]).read_bytes() == record["_assets"][key]
        for key in ("summary", "image", "thermal_image"))
    if not ready:
        temporary = Path(tempfile.mkdtemp(prefix=".archive-", dir=parent))
        try:
            for key in ("summary", "image", "thermal_image"):
                (temporary / record[key]).write_bytes(record["_assets"][key])
            if destination.exists():
                # Existing page content is restored to its original bytes.
                for item in temporary.iterdir():
                    os.replace(item, destination / item.name)
            else:
                os.replace(temporary, destination)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    url = base_url.rstrip("/") + "/summaries/demos/" + quote(name) + "/" + quote(record["summary"])
    # A public gallery link opens the matching demo dropdown on visitors' phones.
    config = Path(project_dir) / "demo_website_url.txt"
    if config.is_file():
        gallery_url = config.read_text(encoding="utf-8").strip()
        parsed_gallery = urlparse(gallery_url)
        if parsed_gallery.scheme != "https" or not parsed_gallery.hostname:
            raise ValueError("demo_website_url.txt must contain the HTTPS gallery URL")
        url = gallery_url.split("#", 1)[0] + "#demo-" + quote(record["id"], safe="")
    return {"qr_url": url, "image_path": str(destination / record["thermal_image"])}


def start_local_server(directory, port=8765):
    import http.server
    import socket
    import threading
    from functools import partial
    root = Path(directory).resolve()
    configured = os.environ.get("DIVERGENCE_BASE_URL", "").strip().rstrip("/")
    if configured:
        p = urlparse(configured)
        if (p.scheme not in ("http", "https") or not p.hostname
                or p.hostname in ("localhost", "127.0.0.1", "::1") or p.path not in ("", "/")):
            raise ValueError("DIVERGENCE_BASE_URL must be the Jetson's phone-reachable base address")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("8.8.8.8", 80))
            local_ip = probe.getsockname()[0]
        except OSError:
            try:
                local_ip = socket.gethostbyname(socket.gethostname())
            except OSError:
                local_ip = "127.0.0.1"
    class Handler(http.server.SimpleHTTPRequestHandler):
        def send_head(self):
            target = Path(self.translate_path(self.path)).resolve()
            try:
                relative = target.relative_to(root)
            except ValueError:
                self.send_error(404)
                return None
            if (not relative.parts or relative.parts[0] not in {"summaries", "images", "thermal", "qrcodes", "demos"}
                    or target.suffix.lower() not in {".html", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
                    or not target.is_file()):
                self.send_error(404)
                return None
            return super().send_head()
    server = http.server.ThreadingHTTPServer(("", port), partial(Handler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = configured or f"http://{local_ip}:{port}"
    if not configured and local_ip.startswith("127."):
        print("Set DIVERGENCE_BASE_URL to the Jetson's network address before phone QR testing")
    return base


E=html.escape
css="""body{font-family:'Helvetica Neue',Arial,sans-serif;max-width:420px;margin:30px auto;padding:24px;background:#fff;color:#000;line-height:1.5}h1{font-size:1.1em;font-weight:bold;text-align:center;margin:0 0 4px}.meta{font-size:.8em;text-align:center;margin-bottom:20px}h2{font-size:1em;font-weight:bold;text-align:center;margin:24px 0 10px}.divider{text-align:center;letter-spacing:2px;margin:16px 0}.sentence{font-size:1.05em;line-height:1.6;margin:14px 0;text-align:left}.image-block{margin:20px 0;text-align:center}.image-block img{max-width:100%;height:auto}.image-caption{font-size:.8em;margin-top:8px;text-align:center}.source{padding:8px 0;margin:6px 0;border-bottom:1px dotted #000}.source-publisher{font-weight:bold;font-size:.85em}.source a,a{color:#000;overflow-wrap:anywhere}.source a{font-size:.8em}.source p{margin:4px 0 0;font-size:.85em}.summary{font-size:.9em;white-space:pre-wrap;text-align:left}.timestamp{font-size:.75em;margin-top:30px;text-align:center}.settings{font-size:.75em;text-align:center;margin:8px 0 20px}"""
def _gallery_strip(value):return html.unescape(re.sub('<[^>]+>','',value or '')).strip()
def settings_graphic_image(record):
    from PIL import Image as PILImage, ImageDraw, ImageFont
    import math as _math
    PRINTER_WIDTH = 384
    try:
        font_tiny = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
        font_val = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24)
    except OSError:
        font_tiny = font_val = ImageFont.load_default()
    bpm = record.get("recorded_bpm")
    emotional_state = record.get("recorded_emotional_state") or ""
    soft_power = record["dials"]["soft_power"]
    overton_dial = record["dials"]["overton"]
    semantic_delta = record["dials"]["semantic_delta"]
    overton_label = next(label for low, high, label in [(0,.15,"policy"),(.15,.35,"popular"),(.35,.55,"sensible"),(.55,.70,"acceptable"),(.70,.85,"radical"),(.85,1.01,"unthinkable")] if low <= overton_dial < high)
    def band5(v, words):
                if v < 0.2: return words[0]
                if v < 0.4: return words[1]
                if v < 0.6: return words[2]
                if v < 0.8: return words[3]
                return words[4]
    cells = [
                {"label": ["BPM"],
                 "value": str(bpm) if bpm else "\u2014",
                 "level": emotional_state.upper() if bpm else "\u2014",
                 "filled": bpm is not None and bpm > 80},
                {"label": ["Soft Power", "Index"],
                 "value": f"{soft_power:.2f}",
                 "level": band5(soft_power, ["Dominant", "Prominent", "Balanced", "Overlooked", "Inverted"]),
                 "filled": soft_power > 0.6},
                {"label": ["Overton", "Window"],
                 "value": f"{overton_dial:.2f}",
                 "level": overton_label.title(),
                 "filled": overton_dial > 0.6},
                {"label": ["Delta"],
                 "value": f"{semantic_delta:.2f}",
                 "level": band5(semantic_delta, ["Near", "Adjacent", "Tangential", "Oblique", "Divergent"]),
                 "filled": semantic_delta > 0.6},
            ]
    def fit_text(draw, text, font, center_x, y, width, height, colour):
                # Fit within the existing cell. The cell and graphic sizes stay fixed.
                box = draw.textbbox((0, 0), text, font=font)
                if box[2] - box[0] <= width and box[3] - box[1] <= height:
                    draw.text((center_x - (box[2]-box[0]) // 2 - box[0], y), text, font=font, fill=colour)
                    return
                size = getattr(font, "size", 15)
                while size > 6:
                    size -= 1
                    try:
                        font = font.font_variant(size=size)
                    except AttributeError:
                        break
                    box = draw.textbbox((0, 0), text, font=font)
                    if box[2] - box[0] <= width and box[3] - box[1] <= height:
                        break
                # Draw to a bounded tile so even a fallback font cannot spill into neighbours.
                tile = PILImage.new("L", (width, height), 0 if colour == 255 else 255)
                td = ImageDraw.Draw(tile)
                td.text(((width - (box[2]-box[0])) // 2 - box[0], -box[1]), text, font=font, fill=colour)
                draw.bitmap((center_x - width // 2, y), tile.point(lambda p: p if colour == 255 else 255-p).convert("1"), fill=colour)
    def build_bites_info_image():
                n        = len(cells)
                margin   = 10          # white space at edges
                gap      = 12          # white space between cells
                usable   = PRINTER_WIDTH - 2 * margin - gap * (n - 1)
                cell_w   = usable // n
                cell_h   = 96          # taller than before
                ry       = 16
                stroke   = 2
                so       = 26
                img_h    = cell_h + so + 24
                img      = PILImage.new("L", (PRINTER_WIDTH, img_h), 255)
                d        = ImageDraw.Draw(img)

                def arc_pts(ox, oy, w, h, flip=False):
                    pts = []
                    for s in range(21):
                        t   = s / 20
                        ang = _math.pi * t
                        px  = ox + w * t
                        py  = oy + (-1 if flip else 1) * h * _math.sin(ang)
                        pts.append((int(px), int(py)))
                    return pts

                for i, cell in enumerate(cells):
                    cx     = margin + i * (cell_w + gap)
                    cx_mid = cx + cell_w // 2
                    y0     = 0

                    top_arc = arc_pts(cx, y0 + so,          cell_w, ry, flip=True)
                    bot_arc = arc_pts(cx, y0 + cell_h + so, cell_w, ry, flip=False)
                    outline = (
                        top_arc +
                        [(cx + cell_w, y0 + so), (cx + cell_w, y0 + cell_h + so)] +
                        list(reversed(bot_arc)) +
                        [(cx, y0 + cell_h + so), (cx, y0 + so)]
                    )
                    d.polygon(outline, fill=255)
                    d.line(outline + [outline[0]], fill=0, width=stroke)

                    div_y = y0 + cell_h + so - 30
                    d.line([(cx + stroke, div_y), (cx + cell_w - stroke, div_y)], fill=0, width=stroke)

                    if cell["filled"]:
                        bot_fill = (
                            [(cx + stroke, div_y), (cx + cell_w - stroke, div_y),
                             (cx + cell_w - stroke, y0 + cell_h + so)] +
                            list(reversed(bot_arc)) +
                            [(cx + stroke, y0 + cell_h + so)]
                        )
                        d.polygon(bot_fill, fill=0)

                    # label (1 or 2 lines), centered near top
                    ly = y0 + ry + 8
                    for lab in cell["label"]:
                        fit_text(d, lab, font_tiny, cx_mid, ly, cell_w - 8, 16, 0)
                        ly += 16

                    # value (bold), a bit below label
                    fit_text(d, cell["value"], font_val, cx_mid, y0 + ry + 48, cell_w - 8, 26, 0)

                    # level word in the divider footer
                    lvl       = cell["level"]
                    lvl_color = 255 if cell["filled"] else 0
                    fit_text(d, lvl, font_tiny, cx_mid, div_y + 12, cell_w - 8, 22, lvl_color)

                return img.convert("1", dither=PILImage.Dither.FLOYDSTEINBERG)
    return build_bites_info_image()

def settings_graphic(record):
    import base64
    output = io.BytesIO()
    settings_graphic_image(record).save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()

def body(d,image):
 m=d.get('image_metadata',{});author=_gallery_strip(m.get('Artist',{}).get('value',''));license_name=_gallery_strip(m.get('LicenseShortName',{}).get('value',''))
 license_url=m.get('LicenseUrl',{}).get('value','')
 credit=E(author)+' · '+(f'<a href="{E(license_url,quote=True)}" target="_blank" rel="noopener">{E(license_name)}</a>' if license_url else E(license_name))
 if d['usb_required']:credit_source=f" · USB source: {E(d['usb_title'])}"
 else:credit_source=''
 dial=d['dials'];settings=f"Soft Power {dial['soft_power']:.2f} · Overton {dial['overton']:.2f} · Delta {dial['semantic_delta']:.2f}"
 source_rows=''.join(f'<div class="source"><div class="source-publisher">{E(s.get("publisher",""))}</div><a href="{E(s.get("url",""),quote=True)}" target="_blank" rel="noopener">{E(s.get("url",""))}</a><p>{E(s.get("why_relevant",""))}</p></div>' for s in d.get('sources',[]))
 sentence=E(d['text']).replace('\n','<br>')
 return f'''<h1>{E(d['topic'])} — {E(d['country'])}</h1><div class="meta">U/PG{credit_source}</div>
<div class="divider">- - - - - - - - - - - -</div>
<h2>Output</h2><div class="sentence">{sentence}</div><div class="divider">- - - - - - - - - - - -</div>
<h2>Image — {E(d.get('delta_topic',d['image_title']))}</h2><div class="image-block"><a href="{E(d['image_source'],quote=True)}" target="_blank" rel="noopener"><img src="{image}" alt="{E(d['image_title'],quote=True)}" loading="lazy"></a><div class="image-caption">{E(d['image_title'])}<br>{credit}<br><a href="{E(d['image_source'],quote=True)}" target="_blank" rel="noopener">Wikimedia Commons source</a><br>Print version: resized, contrast enhanced and dithered; same image licence.</div></div>
<div class="divider">- - - - - - - - - - - -</div><h2>Sources</h2>{source_rows}
<div class="divider">- - - - - - - - - - - -</div><h2>Bites Info</h2><div class="image-block"><img class="settings-graphic" src="{settings_graphic(d)}" alt="BPM, Soft Power, Overton and Delta" style="width:384px;max-width:100%;image-rendering:pixelated"></div><div class="timestamp">Run timestamp: {E(d.get('recorded_at',''))}</div>'''
def page(d,image):
 return '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+E(d['topic']+' — '+d['country'])+'</title><style>'+css+'</style></head><body>'+body(d,image)+'</body></html>'



def export_gallery(records, target):
    import base64
    template = Path(__file__).with_name("gallery-template.html").read_text(encoding="utf-8")
    rows = []
    for d in records:
        if d["content_filter"] != 1:
            continue
        mime = {".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".png":"image/png", ".gif":"image/gif", ".webp":"image/webp"}[Path(d["image"]).suffix.lower()]
        embedded = "data:" + mime + ";base64," + base64.b64encode(d["_assets"]["image"]).decode()
        label = d["country"] + " — " + (d.get("usb_title", d["topic"]) if d["usb_required"] else d["topic"])
        rows.append('<details id="demo-' + E(d["id"]) + '"><summary>' + E(label) + '</summary><article class="receipt">' + body(d, embedded) + '</article></details>')
    Path(target).write_text(template.replace("{{DEMOS}}", "".join(rows)), encoding="utf-8")
    print("Gallery saved:", target, "(" + str(len(rows)) + " green demos)")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check demo folders without starting hardware or making API calls")
    parser.add_argument("directory", nargs="?", default=str(Path(__file__).parent / "demos"))
    parser.add_argument("--export-gallery", help="Save one HTML gallery with embedded images")
    args = parser.parse_args()
    records, errors = load_catalog(args.directory)
    for d in records:
        print(f"{d['id']}: filter={d['content_filter']} USB={d['usb_required']} dials={d['dials']}")
    for error in errors:
        print("INVALID:", error)
    green = [d for d in records if d["content_filter"] == 1]
    if not green:
        print("ERROR: keep at least one valid enabled green demo for fallback")
    if args.export_gallery and not errors and green:
        export_gallery(records, args.export_gallery)
    raise SystemExit(1 if errors or not green else 0)
