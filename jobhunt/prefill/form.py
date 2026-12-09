"""Playwright helpers that read and fill an application form. No submit/click-anything capability on purpose."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.async_api import Frame, Locator, Page

# Tags every fillable control with a stable data-jh-id and describes it (label, type, options, value).
EXTRACT_JS = r"""
(prefix) => {
  const textOf = (el) => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const byIds = (ids) => (ids || '').split(/\s+/).filter(Boolean).map(i => textOf(document.getElementById(i))).join(' ').trim();
  const out = [];
  window.__jhSeq = window.__jhSeq || 0;
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.getAttribute('type') || (el.tagName === 'INPUT' ? 'text' : el.tagName)).toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image', 'search'].includes(type) || el.disabled) continue;
    // Widget internals (e.g. react-select's hidden "required" proxy input) are not real fields.
    if (type !== 'file' && el.getAttribute('aria-hidden') === 'true') continue;
    const rect = el.getBoundingClientRect();
    const visible = rect.width > 0 && rect.height > 0 && getComputedStyle(el).visibility !== 'hidden';
    const isChoice = type === 'radio' || type === 'checkbox';
    if (!visible && type !== 'file' && !isChoice) continue;
    if (!el.dataset.jhId) el.dataset.jhId = prefix + (++window.__jhSeq);
    let label = '';
    if (el.id) label = textOf(document.querySelector(`label[for="${CSS.escape(el.id)}"]`));
    if (!label) label = textOf(el.closest('label'));
    if (!label) label = el.getAttribute('aria-label') || '';
    if (!label) label = byIds(el.getAttribute('aria-labelledby'));
    if (!label) label = el.getAttribute('placeholder') || el.name || '';
    let question = '';
    const group = el.closest('fieldset, [role="group"], [role="radiogroup"]');
    if (group) question = byIds(group.getAttribute('aria-labelledby')) || textOf(group.querySelector('legend'))
                          || group.getAttribute('aria-label') || textOf(group.querySelector('[id$="label"], label'));
    if (question === label) question = '';
    const weak = !label || label === (el.getAttribute('placeholder') || '') || /^[0-9a-f-]{20,}$/i.test(label)
                 || /^(attach|upload|browse|select|choose|start typing|search)/i.test(label);
    if (!question && (weak || isChoice)) {
      // Generic labels ("Attach", "Start typing...") need the question text: take the closest
      // label-like element that comes before this control inside its nearest container.
      const LABELISH = 'label, legend, h3, h4, [class*="label" i], [class*="title" i], [class*="question" i]';
      for (let node = el.parentElement, depth = 0; node && depth < 6 && !question; depth++, node = node.parentElement) {
        let best = '';
        for (const cand of node.querySelectorAll(LABELISH)) {
          if (cand.contains(el) || !(cand.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
          if (cand.querySelector('input, select, textarea')) continue;  // belongs to another control
          if (cand.tagName === 'LABEL' && cand.htmlFor && cand.htmlFor !== el.id) continue;
          const t = textOf(cand);
          if (t && t !== label && t.length < 300) best = t;
        }
        question = best;
      }
    }
    out.push({
      id: el.dataset.jhId,
      tag: el.tagName.toLowerCase(),
      type,
      role: el.getAttribute('role') || '',
      name: el.name || '',
      html_id: el.id || '',
      label: label.slice(0, 300),
      question: question.slice(0, 300),
      required: el.required || el.getAttribute('aria-required') === 'true',
      options: el.tagName === 'SELECT' ? Array.from(el.options).map(o => o.text.trim()).filter(Boolean).slice(0, 80) : [],
      choice_value: isChoice ? (el.value || '') : '',
      current: isChoice ? (el.checked ? 'checked' : '') : (type === 'file' ? (el.files && el.files.length ? 'file attached' : '') : (el.value || '').slice(0, 120)),
    });
  }
  return out;
}
"""


@dataclass
class FormSession:
    page: Page
    resume_path: Path | None = None
    documents: dict[str, Path] = field(default_factory=dict)  # e.g. transcript, certificates, cover_letter
    frames: dict[str, Frame] = field(default_factory=dict)
    actions: list[dict[str, Any]] = field(default_factory=list)

    async def scan(self) -> list[dict[str, Any]]:
        fields: list[dict[str, Any]] = []
        for i, frame in enumerate(self.page.frames):
            try:
                items = await frame.evaluate(EXTRACT_JS, f"f{i}-")
            except Exception:
                continue  # cross-origin or detached frame
            for item in items:
                self.frames[item["id"]] = frame
                fields.append(item)
        return fields

    def _loc(self, field_id: str) -> Locator:
        frame = self.frames.get(field_id)
        if frame is None:
            raise ValueError(f"Unknown field_id {field_id!r}; call list_fields to refresh ids.")
        return frame.locator(f'[data-jh-id="{field_id}"]').first

    def _log(self, action: str, field_id: str, value: Any) -> None:
        self.actions.append({"action": action, "field_id": field_id, "value": value})

    async def fill_text(self, field_id: str, value: str) -> str:
        loc = self._loc(field_id)
        await loc.fill(value, timeout=5_000)
        self._log("fill_text", field_id, value)
        return "ok"

    async def choose_option(self, field_id: str, option: str) -> str:
        loc = self._loc(field_id)
        options: list[str] = await loc.evaluate("el => Array.from(el.options).map(o => o.text.trim())")
        want = option.strip().casefold()
        match = next((o for o in options if o.casefold() == want), None) \
            or next((o for o in options if want in o.casefold()), None)
        if match is None:
            raise ValueError(f"No option matching {option!r}. Options: {options}")
        await loc.select_option(label=match, timeout=5_000)
        self._log("choose_option", field_id, match)
        return f"selected {match!r}"

    async def set_checked(self, field_id: str, checked: bool) -> str:
        loc = self._loc(field_id)
        try:
            await loc.set_checked(checked, timeout=3_000)
        except Exception:
            # Custom-styled radios/checkboxes hide the real input; toggle it directly.
            await loc.evaluate("(el, c) => { if (el.checked !== c) el.click(); }", checked)
        self._log("set_checked", field_id, checked)
        return "ok"

    async def type_and_pick(self, field_id: str, text: str) -> str:
        """For autocomplete/combobox inputs: type, then accept the first suggestion."""
        loc = self._loc(field_id)
        await loc.click(timeout=5_000)
        await loc.fill("")
        await loc.press_sequentially(text, delay=40)
        await self.page.wait_for_timeout(900)
        await loc.press("ArrowDown")
        await loc.press("Enter")
        self._log("type_and_pick", field_id, text)
        value = await loc.input_value()
        return f"typed {text!r}; field now shows {value!r} (empty can be normal for comboboxes)"

    async def upload_resume(self, field_id: str) -> str:
        if not self.resume_path or not self.resume_path.exists():
            raise ValueError("No resume file available to upload.")
        await self._loc(field_id).set_input_files(str(self.resume_path), timeout=10_000)
        self._log("upload_resume", field_id, self.resume_path.name)
        return f"uploaded {self.resume_path.name}"

    async def upload_document(self, field_id: str, name: str) -> str:
        path = self.documents.get(name)
        if path is None:
            raise ValueError(f"No document named {name!r}. Available: {sorted(self.documents) or 'none'}")
        await self._loc(field_id).set_input_files(str(path), timeout=10_000)
        self._log("upload_document", field_id, f"{name}: {path.name}")
        return f"uploaded {path.name}"


def resolve_documents(profile: dict[str, Any]) -> dict[str, Path]:
    """profile.documents maps a name to a file path; missing files are skipped."""
    docs = {}
    for name, p in (profile.get("documents") or {}).items():
        if p and Path(p).exists():
            docs[name] = Path(p)
    return docs


APPLY_LINKS_JS = r"""() => {
  const rx = /^(jetzt |online[- ])?(bewerben|bewerbung|apply|apply now|apply for this (job|position)|zur (online-?)?bewerbung|extern(e)? bewerbung|zum stellenangebot|info zur bewerbung)\b/i;
  const out = [];
  for (const e of document.querySelectorAll('a, button, [role="button"]')) {
    const text = (e.innerText || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
    if (!text || text.length > 60 || !rx.test(text)) continue;
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    out.push({text, href: e.href || '', tag: e.tagName.toLowerCase()});
  }
  const mails = Array.from(document.querySelectorAll('a[href^="mailto:"]')).map(a => a.href.slice(7).split('?')[0]);
  return {links: out, emails: [...new Set(mails)]};
}"""

MIN_FIELDS = 3


async def find_application_form(page: Page, max_hops: int = 2) -> dict[str, Any]:
    """Get from a job-ad page to its application form by following Apply/Bewerben links.

    Only navigates (follows links / presses apply buttons); never fills or submits anything.
    Returns {"fields": n, "emails": [...], "url": final_url}.
    """
    emails: list[str] = []
    for _ in range(max_hops + 1):
        fields = await FormSession(page=page).scan()
        if len([f for f in fields if f["type"] not in ("checkbox", "radio")]) >= MIN_FIELDS:
            return {"fields": len(fields), "emails": emails, "url": page.url, "page": page}
        found = await page.evaluate(APPLY_LINKS_JS)
        emails = list(dict.fromkeys(emails + found["emails"]))
        link = next((l for l in found["links"]
                     if l["href"].startswith(("http", "file:")) and l["href"] != page.url), None)
        try:
            if link:
                await page.goto(link["href"], wait_until="domcontentloaded", timeout=45_000)
            else:
                button = next((l for l in found["links"] if not l["href"]), None)
                if button is None:
                    break
                async with page.context.expect_page(timeout=4_000) as new_page_info:
                    await page.get_by_text(button["text"], exact=True).first.click(timeout=5_000)
                page = await new_page_info.value  # opened a new tab
        except Exception:
            pass  # the button revealed content or navigated in place; rescan below
        try:
            await page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            pass
    fields = await FormSession(page=page).scan()
    return {"fields": len(fields), "emails": emails, "url": page.url, "page": page}
