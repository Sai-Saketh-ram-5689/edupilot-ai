"""Drive the real EduPilot UI in Microsoft Edge (Playwright) and record what a user sees.

Uses the Microsoft Edge already installed on Windows (no browser download). The backend and the
Vite UI must be running. It calls the live model (free tier): about 1-2 minutes for scripts/demo_plan.json.

usage: uv run python scripts/browser_check.py scripts/demo_plan.json <output folder>
Plan steps (run in order, same page):
  {"new": true}                                  start a new conversation
  {"open": "title prefix"}                       open a conversation from the sidebar
  {"send": "message", "attach": ["path", ...]}   upload files, send, wait for the answer
  {"approve": "schedule_session", "times": 2}    click Approve on the newest matching approval card
  {"reject": "send_notifications"}
  {"download": "Answer key (PDF)"}               click the newest download link with that label
  {"shot": "name"}
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = Path(sys.argv[2])
(out / "downloads").mkdir(parents=True, exist_ok=True)
log = open(out / "log.txt", "a", encoding="utf-8")


def w(text: str) -> None:
    print(text, flush=True)
    log.write(text + "\n")
    log.flush()


def snapshot(page: Page, name: str) -> None:
    chat = page.locator("main div.overflow-y-auto").first
    chat.evaluate("el => el.scrollTo(0, el.scrollHeight)")
    page.wait_for_timeout(600)
    page.screenshot(path=str(out / f"{name}.png"))
    page.screenshot(path=str(out / f"{name}_full.png"), full_page=True)


def last_assistant_dump(page: Page) -> None:
    msgs = page.locator("main .mb-6")
    n = msgs.count()
    if not n:
        return
    last = msgs.nth(n - 1)
    w("  ASSISTANT TEXT: " + last.locator(".prose-chat, span").first.inner_text()[:1500].replace("\n", " / "))
    cards = last.locator("div.rounded-xl")
    for i in range(cards.count()):
        head = cards.nth(i).locator("div.border-b").first
        w("  CARD: " + (head.inner_text().replace("\n", " | ")[:300] if head.count() else "?"))
    for i in range(last.locator("div.rounded-lg.border.p-3").count()):
        item = last.locator("div.rounded-lg.border.p-3").nth(i)
        w("    APPROVAL: " + item.inner_text().replace("\n", " | ")[:400])


def inspector_dump(page: Page) -> None:
    rows = page.locator("aside").last.locator("div.rounded-lg.border.border-slate-100")
    w(f"  INSPECTOR ({rows.count()} rows):")
    for i in range(rows.count()):
        w("    - " + rows.nth(i).inner_text().replace("\n", " | ")[:260])
    metrics = page.locator("aside").last.locator("div.grid").first.inner_text().replace("\n", " ")
    w("  METRICS: " + metrics)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(f"PAGEERROR: {e}"))
    page.goto("http://localhost:5173/")
    page.wait_for_load_state("networkidle")
    for idx, step in enumerate(plan):
        tag = f"{idx:02d}"
        w(f"\n=== STEP {tag}: {json.dumps(step)[:300]}")
        t0 = time.time()
        if step.get("new"):
            page.get_by_role("button", name="New conversation").click()
        elif "open" in step:
            page.locator("aside").first.locator("button", has_text=step["open"]).first.click()
            page.wait_for_timeout(1500)
            last_assistant_dump(page)
        elif "send" in step:
            for f in step.get("attach", []):
                page.locator("input[type=file]").set_input_files(f)
                page.wait_for_function("() => !document.body.innerText.includes('Uploading and indexing')", timeout=120000)
                w("  ATTACHED: " + page.locator("form").locator("xpath=..").inner_text()[:300].replace("\n", " "))
            page.locator("textarea").fill(step["send"])
            page.locator("button[type=submit]").click()
            page.wait_for_timeout(1500)
            page.wait_for_function("() => !document.body.innerText.includes('Working...')", timeout=900000)
            page.wait_for_timeout(800)
            w(f"  took {time.time() - t0:.1f}s")
            last_assistant_dump(page)
            inspector_dump(page)
            snapshot(page, f"{tag}_send")
        elif "approve" in step or "reject" in step:
            kind = step.get("approve") or step.get("reject")
            label = "Approve" if "approve" in step else "Reject"
            items = page.locator("main div.rounded-lg.border.p-3").filter(has_text=kind)
            item = items.last
            btn = item.get_by_role("button", name=label)
            if step.get("times", 1) > 1:
                btn.dblclick()  # a teacher double-clicking
            else:
                btn.click()
            page.wait_for_timeout(2500)
            w("  RESULT: " + item.inner_text().replace("\n", " | ")[:600])
            if step.get("times", 1) > 1 and btn.count():
                w("  (Approve button still visible after double click)")
            snapshot(page, f"{tag}_{label.lower()}")
        elif "race_approve" in step:
            item = page.locator("main div.rounded-lg.border.p-3").filter(has_text=step["race_approve"]).last
            aid = item.locator("div.font-mono").first.inner_text().split(" - ")[0].strip()
            codes = page.evaluate("""async (id) => {
                const post = () => fetch(`/api/approvals/${id}/approve`, {method: 'POST',
                    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({decided_by: 'teacher'})})
                    .then(async r => [r.status, (await r.json()).detail || 'ok'])
                return Promise.all([post(), post()])
            }""", aid)
            w(f"  RACE {aid}: two simultaneous approve requests -> {codes}")
        elif "click_text" in step:
            page.locator("main").get_by_text(step["click_text"]).last.click()
            page.wait_for_timeout(800)
            snapshot(page, f"{tag}_click")
        elif "download" in step:
            link = page.locator("main a[download]", has_text=step["download"]).last
            with page.expect_download() as dl:
                link.click()
            d = dl.value
            target = out / "downloads" / d.suggested_filename
            d.save_as(str(target))
            w(f"  DOWNLOADED {d.suggested_filename} ({target.stat().st_size} bytes)")
        elif "shot" in step:
            snapshot(page, f"{tag}_{step['shot']}")
    if errors:
        w("\nBROWSER CONSOLE ERRORS/WARNINGS:\n  " + "\n  ".join(errors[:30]))
    else:
        w("\nNo browser console errors.")
    browser.close()
