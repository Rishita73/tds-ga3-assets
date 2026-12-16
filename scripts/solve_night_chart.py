"""Automated solver for GA6 Question 2 ("The chart without a CSV").

Polls /night-chart-status, and when active, fetches /questionData, extracts the
assignment ID and daily revenue values using DOM/JS inspection + Playwright hover
+ optional Gemini Vision fallback, writes report.json / README.md / extract.txt,
commits & pushes them, and submits the commit permalink to /night-chart-submit.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://exam.sanand.workers.dev"
QUESTION_ID = "q-night-chart-server"
REPO_ROOT = Path(__file__).resolve().parent.parent


def http_json(url: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_status(email: str, quiz_sign: str) -> dict:
    qs = urllib.parse.urlencode(
        {"email": email, "quizSign": quiz_sign, "questionId": QUESTION_ID}
    )
    return http_json(f"{BASE_URL}/night-chart-status?{qs}")


def extract_with_gemini(screenshot_bytes: bytes, page_text: str, api_key: str) -> dict | None:
    """Use Gemini Vision API as a fallback/cross-check to read the chart."""
    b64 = base64.b64encode(screenshot_bytes).decode("ascii")
    prompt = (
        "Read this chart and page text carefully. Extract:\n"
        "1. `assignment`: the exact assignment ID string shown on the page.\n"
        "2. `values`: a JSON object mapping each date code (like D01, D02, ...) to its "
        "exact whole-dollar integer revenue value.\n"
        "Return ONLY valid JSON with keys `assignment` and `values`.\n\n"
        f"Page text:\n{page_text[:4000]}"
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(api_key)}"
    )
    try:
        res = http_json(url, method="POST", body=payload)
        text = res["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except Exception as exc:
        print(f"Gemini fallback failed: {exc}", file=sys.stderr)
        return None


def extract_chart_data(question_url: str, gemini_api_key: str | None) -> tuple[dict, str]:
    """Open /questionData in Playwright and extract assignment ID + D01..Dnn values."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(question_url, wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(2000)

        page_text = page.inner_text("body")
        screenshot_bytes = page.screenshot(full_page=True)

        # 1. Try extracting structured JS/DOM chart data directly from the page.
        dom_data = page.evaluate(
            """() => {
                const out = { text: document.body.innerText, charts: [], svgs: [] };
                // Chart.js v3/v4 instances
                if (window.Chart && window.Chart.instances) {
                    const insts = Object.values(window.Chart.instances);
                    for (const c of insts) {
                        out.charts.push({
                            type: 'chartjs',
                            labels: c.data?.labels || [],
                            datasets: (c.data?.datasets || []).map(d => ({ label: d.label, data: d.data }))
                        });
                    }
                }
                // SVG text / aria-labels / data attributes
                for (const svg of document.querySelectorAll('svg')) {
                    const texts = [...svg.querySelectorAll('text, title')].map(el => el.textContent.trim()).filter(Boolean);
                    const attrs = [...svg.querySelectorAll('[aria-label], [data-value], [data-label]')].map(el => ({
                        aria: el.getAttribute('aria-label'),
                        val: el.getAttribute('data-value'),
                        lbl: el.getAttribute('data-label')
                    }));
                    out.svgs.push({ texts, attrs });
                }
                return out;
            }"""
        )
        browser.close()

    # Try to parse assignment ID from page text
    assignment = None
    for pattern in [
        r"(?i)assignment(?:\s*id)?\s*[:#]\s*([A-Za-z0-9_-]{4,})",
        r"(?i)id\s*[:#]\s*([A-Za-z0-9_-]{4,})",
    ]:
        m = re.search(pattern, page_text)
        if m:
            assignment = m.group(1).strip()
            break

    values: dict[str, int] = {}
    # Parse Chart.js if present
    for chart in dom_data.get("charts", []):
        labels = chart.get("labels") or []
        datasets = chart.get("datasets") or []
        if labels and datasets:
            data = datasets[0].get("data") or []
            for lbl, val in zip(labels, data):
                if re.match(r"^D\d+$", str(lbl).strip()):
                    values[str(lbl).strip()] = int(round(float(val)))

    # Parse D01..Dnn from SVG aria-labels/data-value if Chart.js wasn't used
    if not values:
        for svg in dom_data.get("svgs", []):
            for item in svg.get("attrs", []):
                blob = " ".join(str(x) for x in item.values() if x)
                m = re.search(r"(D\d+)\D+(\d[\d,]*)", blob)
                if m:
                    values[m.group(1)] = int(m.group(2).replace(",", ""))

    # Use Gemini Vision if DOM extraction didn't get both assignment & values
    if (not assignment or not values) and gemini_api_key:
        gem = extract_with_gemini(screenshot_bytes, page_text, gemini_api_key)
        if gem:
            assignment = assignment or gem.get("assignment")
            if not values and isinstance(gem.get("values"), dict):
                values = {
                    str(k).strip(): int(round(float(str(v).replace(",", "").replace("$", ""))))
                    for k, v in gem["values"].items()
                }

    if not assignment or not values:
        raise RuntimeError(
            f"Could not extract complete chart data. assignment={assignment!r}, "
            f"values_count={len(values)}"
        )

    return {"assignment": assignment, "values": values}, page_text


def git_publish_and_get_commit(repo_slug: str) -> str:
    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], cwd=REPO_ROOT, check=True)
    subprocess.run(
        ["git", "config", "user.email", "github-actions[bot]@users.noreply.github.com"],
        cwd=REPO_ROOT,
        check=True,
    )
    subprocess.run(["git", "add", "report.json", "README.md", "extract.txt"], cwd=REPO_ROOT, check=True)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=REPO_ROOT)
    if diff.returncode != 0:
        subprocess.run(
            ["git", "commit", "-m", "Publish night chart report.json"],
            cwd=REPO_ROOT,
            check=True,
        )
        subprocess.run(["git", "push", "origin", "main"], cwd=REPO_ROOT, check=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    return f"https://github.com/{repo_slug}/blob/{commit}/report.json"


def main() -> int:
    email = os.environ["GA6_EMAIL"].strip()
    quiz_sign = os.environ["GA6_QUIZ_SIGN"].strip()
    gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
    repo_slug = os.environ.get("GITHUB_REPOSITORY", "Rishita73/tds-ga3-assets")

    status = check_status(email, quiz_sign)
    print("Status:", json.dumps({"active": status.get("active"), "score": status.get("score")}))

    if "--check-only" in sys.argv:
        gh_out = os.environ.get("GITHUB_OUTPUT")
        should_run = bool(status.get("active")) and float(status.get("score", 0)) < 1.0
        active_str = "true" if should_run else "false"
        if gh_out:
            with open(gh_out, "a", encoding="utf-8") as f:
                f.write(f"active={active_str}\n")
                f.write(f"score={status.get('score', 0)}\n")
        return 0

    if not status.get("active"):
        print("Chart is not active right now. Exiting.")
        return 0

    qs = urllib.parse.urlencode(
        {"email": email, "quizSign": quiz_sign, "questionId": QUESTION_ID}
    )
    question_url = f"{BASE_URL}/questionData?{qs}"

    report, _ = extract_chart_data(question_url, gemini_api_key)

    (REPO_ROOT / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (REPO_ROOT / "README.md").write_text(
        "# Night Chart Report\n\n"
        f"Automated extraction for assignment `{report['assignment']}`.\n\n"
        "- `report.json`: Extracted daily whole-dollar revenue values.\n"
        "- `extract.txt`: Extraction method summary.\n",
        encoding="utf-8",
    )
    (REPO_ROOT / "extract.txt").write_text(
        "Automated extraction via Playwright DOM/Chart inspection with Gemini Vision fallback.\n"
        "See scripts/solve_night_chart.py for the full reproducible script.\n",
        encoding="utf-8",
    )

    permalink = git_publish_and_get_commit(repo_slug)
    print("Published permalink:", permalink)

    res = http_json(
        f"{BASE_URL}/night-chart-submit",
        method="POST",
        body={"email": email, "quizSign": quiz_sign, "url": permalink},
    )
    print("Submission result:", json.dumps(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
