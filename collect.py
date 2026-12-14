"""Read the three public HLJ notice indexes. Do not fetch articles or attachments."""
import json
import re
from datetime import date, datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import build_opener, HTTPRedirectHandler, Request

BASE = "https://www.hljsgwy.org.cn/tyzpwb/website/queryMore.htm?mkxh="
MIN_ROWS = {"2": 3, "1": 152, "5": 104}


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Index(HTMLParser):
    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.rows = []
        self.line = None

    def handle_starttag(self, tag, attrs):
        if tag in ("tr", "li"):
            self.line, self.links, self.full = [], [], ""
        if self.line is not None:
            self.links.extend(v for k, v in attrs if k in ("onclick", "href") and v)
            if tag == "a":
                self.full = dict(attrs).get("title") or ""

    def handle_data(self, data):
        if self.line is not None:
            self.line.append(data.strip())

    def handle_endtag(self, tag):
        if tag not in ("tr", "li") or self.line is None:
            return
        text = "".join(self.line)
        self.line = None
        match = re.search(r"20\d\d-\d\d-\d\d", text)
        if not match:
            return
        label = re.sub(r"^\s*\[[^]]+\]\s*[|｜]?\s*", "", text.replace(match[0], "")).strip()
        if len(self.full) > len(label) or (self.full and label.endswith(("...", "…"))):
            label = self.full
        label = " ".join(label.replace("\u200b", "").split())
        if len(label) < 6 or not re.search(r"[\u4e00-\u9fff]", label):
            return
        attrs = " ".join(self.links)
        number = re.search(r"[?&]tzid=(\d+)", attrs) or re.search(
            r"""\bqueryDetail\s*\(\s*['"]?""" + self.channel + r"""['"]?\s*,\s*['"]?(\d+)['"]?\s*\)""", attrs)
        if not number or not 0 < int(number[1]) < 10**10 or len(label) > 300:
            raise ValueError("Invalid public detail link or title")
        self.rows.append([label, date.fromisoformat(match[0]).isoformat(), int(number[1])])


def collect():
    opener = build_opener(DirectOnly)
    result = {"checked": {}, "pages": {}}
    for channel, minimum in MIN_ROWS.items():
        req = Request(BASE + channel, headers={"User-Agent": "XiaogongNoticeIndex/1.0", "Cache-Control":"no-cache"})
        with opener.open(req, timeout=16) as response:
            data = response.read(4000001)
            if response.status != 200 or len(data)>4000000:
                raise ValueError("Invalid response")
        try:
            html = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            html = data.decode("gb18030")
        parser = Index(channel)
        parser.feed(html)
        parser.close()
        rows = parser.rows
        latest = max((x[1] for x in rows), default="")
        print("Channel", channel, "rows", len(rows), "latest", latest, flush=True)
        now = datetime.now(timezone.utc)
        if (len(rows)>1000 or not rows or len({x[2] for x in rows})!=len(rows)
                or (latest[:4]<="2026" and len(rows)<minimum)
                or latest>(now+timedelta(hours=8)).date().isoformat()):
            raise ValueError("Unexpected index, preserving previous data")
        result["pages"][channel] = rows
        result["checked"][channel] = now.isoformat()
    return result


if __name__ == "__main__":
    result = collect()
    path = Path("index.json")
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        for channel, rows in result["pages"].items():
            before = old["pages"][channel]
            if max(r[1] for r in rows) < max(r[1] for r in before):
                raise ValueError("Stale response")
            if max(r[1][:4] for r in rows) == max(r[1][:4] for r in before) and len(rows)<len(before):
                raise ValueError("Truncated list")
    path.write_text(json.dumps(result,ensure_ascii=False,indent=1)+"\n", encoding="utf-8")
