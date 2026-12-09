from jobhunt.llm.prefiller import PrefillReport, build_prefiller
from jobhunt.llm.scorer import JobScore, build_scorer, scoring_input


def test_agents_construct_without_api_calls():
    scorer = build_scorer("gpt-4.1-mini")
    assert scorer.output_type is JobScore
    pre = build_prefiller()
    assert pre.output_type is PrefillReport
    names = {t.name for t in pre.tools}
    assert names == {"list_fields", "fill_text", "choose_option", "set_checked", "type_and_pick", "upload_resume",
                     "upload_document"}
    assert not any("submit" in n or "click" in n for n in names)
    assert "<job>" in scoring_input("r", "t", "c", "l", "d")
