"""Scoring through a custom OpenAI-compatible endpoint (stub server), as used for Gemini/Ollama."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from jobhunt.config import Settings

REQUESTS = []


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append((self.path, self.headers.get("Authorization"), body))
        content = json.dumps({"score": 77, "verdict": "possible", "summary": "ok", "matching_skills": ["Python"],
                              "missing_skills": [], "red_flags": ["German C1 required"]})
        out = json.dumps({"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                          "choices": [{"index": 0, "finish_reason": "stop",
                                       "message": {"role": "assistant", "content": content}}],
                          "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def test_scoring_via_compatible_provider():
    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from jobhunt.llm import provider
        from jobhunt.llm.scorer import JobScore, build_scorer, score_job

        provider._configured = False
        settings = Settings(llm_base_url=f"http://127.0.0.1:{server.server_port}/v1", llm_api_key="free-key",
                            openai_model="stub-model", llm_max_retries=0)
        provider.configure_llm(settings)
        res = asyncio.run(score_job(build_scorer(settings.openai_model), "resume " * 50, "Masterarbeit KI",
                                    "Bosch", "Stuttgart", "Python, Deutsch C1", "Thesis", {"german_level": "A2"}))
        assert isinstance(res, JobScore) and res.score == 77
        path, auth, body = REQUESTS[-1]
        assert path == "/v1/chat/completions" and auth == "Bearer free-key" and body["model"] == "stub-model"
        assert body["response_format"]["type"] == "json_schema"
        assert "german_level: A2" in body["messages"][-1]["content"]
    finally:
        server.shutdown()
        from agents import set_default_openai_api

        set_default_openai_api("responses")
