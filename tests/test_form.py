import asyncio
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from jobhunt.prefill.form import FormSession

FIXTURE = Path(__file__).parent / "fixtures" / "form.html"


def test_scan_and_fill(tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")

    async def go():
        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception as e:  # browsers not installed
                pytest.skip(f"chromium unavailable: {e}")
            page = await browser.new_page()
            await page.goto(FIXTURE.as_uri())
            form = FormSession(page=page, resume_path=resume)
            fields = {f["label"] or f["name"]: f for f in await form.scan()}
            assert "csrf" not in fields
            assert fields["First name *"]["required"] is True
            assert fields["Phone"]["name"] == "phone"
            assert fields["Years of experience"]["options"] == ["0-1", "2-4", "5+"]
            no = next(f for f in fields.values() if f["choice_value"] == "no")
            assert no["question"] == "Do you require sponsorship?"
            cover = next(f for f in fields.values() if f["html_id"] == "cover_letter")
            assert cover["label"] == "Attach" and cover["question"] == "Cover Letter"

            await form.fill_text(fields["First name *"]["id"], "Ada")
            await form.choose_option(fields["Years of experience"]["id"], "2-4 ")
            await form.set_checked(no["id"], True)
            await form.upload_resume(fields["Resume/CV"]["id"])
            with pytest.raises(ValueError):
                await form.choose_option(fields["Years of experience"]["id"], "10+")

            after = {f["id"]: f for f in await form.scan()}
            assert after[fields["First name *"]["id"]]["current"] == "Ada"
            assert after[fields["Years of experience"]["id"]]["current"] == "2-4"
            assert after[no["id"]]["current"] == "checked"
            assert after[fields["Resume/CV"]["id"]]["current"] == "file attached"
            assert len(form.actions) == 4
            await browser.close()

    asyncio.run(go())


def test_find_application_form_follows_apply_link(tmp_path):
    from jobhunt.prefill.form import find_application_form

    ad = tmp_path / "ad.html"
    ad.write_text(f'<h1>Masterarbeit KI</h1><a href="{FIXTURE.as_uri()}">Jetzt bewerben</a>'
                  '<a href="mailto:jobs@acme.de">jobs@acme.de</a>', encoding="utf-8")

    async def go():
        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            page = await browser.new_page()
            await page.goto(ad.as_uri())
            found = await find_application_form(page)
            assert found["url"] == FIXTURE.as_uri() and found["fields"] >= 3
            assert found["emails"] == ["jobs@acme.de"]
            await browser.close()

    asyncio.run(go())


def test_application_routes():
    from jobhunt.pipeline import application_routes

    links, emails = application_routes(
        "Mehr unter www.acme.de. Bewerbung: https://karriere.acme.de/job/123. Fragen an HR@Acme.de.", ["x@y.de"])
    assert links == ["https://karriere.acme.de/job/123"]
    assert emails == ["x@y.de", "hr@acme.de"]
