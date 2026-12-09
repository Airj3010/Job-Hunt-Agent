import httpx
import openai

from jobhunt.pipeline import is_config_error, llm_error_message


def _err(cls, status, body):
    resp = httpx.Response(status, request=httpx.Request("POST", "http://x/v1/chat/completions"))
    return cls(f"Error code: {status}", response=resp, body=body)


def test_gemini_bad_key_is_readable_and_fatal():
    e = _err(openai.BadRequestError, 400,
             [{"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}])
    msg = llm_error_message(e)
    assert msg == "HTTP 400: Please pass a valid API key"
    assert is_config_error(e, msg)


def test_ordinary_bad_request_is_not_fatal():
    e = _err(openai.BadRequestError, 400, {"error": {"message": "Request payload too large"}})
    msg = llm_error_message(e)
    assert "payload too large" in msg
    assert not is_config_error(e, msg)


def test_plain_exception_passes_through():
    e = ValueError("boom")
    assert llm_error_message(e) == "boom"
    assert not is_config_error(e, "boom")


import asyncio

from jobhunt.llm.ratelimit import RateLimiter, is_daily_quota, retry_after_seconds

GEMINI_429 = ("You exceeded your current quota.\n* Quota exceeded for metric: "
              "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 15, "
              "description: Generate content requests per minute limit exceeded on Free Tier.\n"
              "Please retry in 59.587692117s.")


def test_retry_after_is_read_from_gemini_message():
    e = _err(openai.RateLimitError, 429, {"error": {"message": GEMINI_429}})
    assert 60 <= retry_after_seconds(e, GEMINI_429) < 61
    assert not is_daily_quota(GEMINI_429)
    assert not is_config_error(e, llm_error_message(e))
    assert is_daily_quota("Generate content requests per day limit exceeded")


def test_rate_limiter_spaces_calls():
    t = [0.0]
    slept = []

    async def fake_sleep(s):
        slept.append(s)
        t[0] += s

    async def run():
        rl = RateLimiter(12, clock=lambda: t[0], sleep=fake_sleep)
        for _ in range(4):
            await rl.wait()
        rl.pause(30)
        await rl.wait()

    asyncio.run(run())
    assert slept[:3] == [5.0, 5.0, 5.0]   # 12/min -> one call every 5s
    assert slept[3] == 30.0                # a 429 pause pushes the next call back
