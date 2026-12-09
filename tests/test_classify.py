import pytest

from jobhunt.classify import classify, has_any_type


@pytest.mark.parametrize("title,hints,expected", [
    ("Masterarbeit im Qualitätsmanagement", None, ["thesis"]),
    ("Bachelor-/Masterabschlussarbeit KI (m/w/d)", None, ["thesis"]),
    ("Master Thesis: LLM agents for code review", None, ["thesis"]),
    ("Masterand*in Machine Learning", None, ["thesis"]),
    ("Praktikum mit anschließender Abschlussarbeit (m/w/d)", None, ["thesis", "internship"]),
    ("Werkstudentin Data Science", None, ["working_student"]),
    ("Jahrespraktikum Informatik", None, ["internship"]),
    ("Pflichtpraktikum Softwareentwicklung", None, ["internship"]),
    ("Software Engineering Intern", None, ["internship"]),
    ("Internal Audit Specialist", None, ["other"]),
    ("International Sales Representative", None, ["other"]),
    ("Traineeprogramm IT (w/m/d)", None, ["graduate_trainee"]),
    ("IT-Trainee Digitalisierung", None, ["graduate_trainee"]),
    ("Graduate Program Finance 2027", None, ["graduate_trainee"]),
    ("Hochschulabsolvent als Trainee", None, ["graduate_trainee"]),
    ("Doktorand (m/w/d) Batterietechnik", None, ["phd"]),
    ("Junior Data Engineer", None, ["entry_level"]),
    ("Bachelor-/Masterthesis (m/w) im Bereich Entwicklung", None, ["thesis"]),
    ("Praktikum im Launch Management & Promotion Marketing", None, ["internship"]),
    ("Synthesis Engineer", None, ["other"]),
    ("Global Management Development Program - Business Track", None, ["graduate_trainee"]),
    ("Data Analyst", ["intern"], ["internship"]),
    ("Data Analyst", ["PRAKTIKUM_TRAINEE"], ["internship"]),
    ("Account Manager", ["permanent"], ["other"]),
])
def test_classify(title, hints, expected):
    assert classify(title, hints) == expected


def test_has_any_type():
    assert has_any_type("internship,thesis", ["thesis"])
    assert not has_any_type("graduate_trainee", ["thesis", "internship"])
    assert has_any_type(None, [])
