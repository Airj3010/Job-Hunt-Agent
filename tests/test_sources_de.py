from jobhunt.sources import arbeitsagentur, closes_missing, feed_key, personio, smartrecruiters

BA = {"maxErgebnisse": 2, "ergebnisliste": [{
    "stellenangebotsart": "ARBEIT", "stellenangebotsTitel": "Masterarbeit im Qualitätsmanagement",
    "stellenlokationen": [{"adresse": {"plz": "91710", "ort": "Gunzenhausen", "region": "BAYERN", "land": "DEUTSCHLAND"}},
                          {"adresse": {"ort": "Hamburg", "region": "HAMBURG", "land": "DEUTSCHLAND"}},
                          {"adresse": {"ort": "Köln", "region": "NORDRHEIN_WESTFALEN", "land": "DEUTSCHLAND"}}],
    "veroeffentlichungszeitraum": {"von": "2026-07-09"}, "firma": "Robert Bosch GmbH",
    "hauptberuf": "Qualitätssicherungstechniker/in", "referenznummer": "15986-REF284847I-7d34425-S",
    "eintrittszeitraum": {"von": "2026-10-29"}, "befristungInMonaten": 6,
}, {"stellenangebotsart": "PRAKTIKUM_TRAINEE", "stellenangebotsTitel": "Jahrespraktikum FOS Informatik",
    "firma": "X GmbH", "referenznummer": "R2", "homeofficemoeglich": True}]}

PERSONIO = """<?xml version="1.0" encoding="UTF-8"?><workzag-jobs><position><id>42</id><office>Berlin</office>
<additionalOffices><office>Munich</office></additionalOffices><name>Working Student Data (d/f/m)</name>
<jobDescriptions><jobDescription><name>Your tasks</name><value><![CDATA[<p>SQL &amp; Python</p>]]></value></jobDescription></jobDescriptions>
<employmentType>working_student</employmentType><seniority>student</seniority><createdAt>2026-12-03T10:48:56+00:00</createdAt>
<applyUrl>https://acme.jobs.personio.de/job/42</applyUrl></position></workzag-jobs>"""

SR = {"totalFound": 1, "content": [{
    "id": "7440", "name": "Abschlussarbeit Embedded Software", "releasedDate": "2026-12-08T16:47:44.089Z",
    "location": {"city": "Stuttgart", "country": "de", "fullLocation": "Stuttgart, BW, Germany", "remote": False},
    "typeOfEmployment": {"id": "intern"}, "experienceLevel": {"id": "internship"}, "function": {"label": "Engineering"},
}]}


def test_arbeitsagentur_parse():
    a, b = arbeitsagentur.parse(BA)
    assert a.company == "Robert Bosch GmbH" and a.external_id == "15986-REF284847I-7d34425-S"
    assert a.location == ("Gunzenhausen, Bayern, Deutschland; Hamburg, Deutschland; "
                          "Köln, Nordrhein-Westfalen, Deutschland")
    assert a.url.endswith("/jobdetail/15986-REF284847I-7d34425-S") and a.description == ""
    assert b.type_hints == ["PRAKTIKUM_TRAINEE"] and "Homeoffice" in b.location


def test_personio_parse():
    [p] = personio.parse(PERSONIO, "acme", "Acme")
    assert p.location == "Berlin; Munich" and "SQL & Python" in p.description
    assert p.apply_url == "https://acme.jobs.personio.de/job/42/apply"
    assert p.type_hints == ["working_student", "student"]


def test_smartrecruiters_parse():
    [j] = smartrecruiters.parse(SR, "BoschGroup", "Bosch")
    assert j.location == "Stuttgart, BW, Germany" and j.raw["board"] == "BoschGroup"
    assert j.type_hints == ["intern", "internship"]


def test_feed_keys_and_closing():
    assert feed_key({"type": "greenhouse", "board": "celonis"}) == "greenhouse:celonis"
    assert feed_key({"type": "arbeitsagentur", "name": "Thesis", "query": "x"}) == "arbeitsagentur:Thesis"
    assert closes_missing({"type": "greenhouse"}) is True
    assert closes_missing({"type": "arbeitsagentur"}) is False
    assert closes_missing({"type": "smartrecruiters", "query": "Praktikum"}) is False
