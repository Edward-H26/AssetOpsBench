"""The evidence episode of the declared runner: the episode of episode.py with the answers that the general agent reads."""

import json

from .episode import QAEpisode


class DeclaredEpisode(QAEpisode):
    """The fact is an observation that an answer can cite, and a submission that its checks do not accept is a refusal, since the
    general agent ends its episode with an answered submission."""

    def read_fact(self):
        answer = super().read_fact()
        fact = answer.get("result")
        if fact is not None:
            answer["observations"] = [{"id": f"fact/{fact['fact_id']}", "text": json.dumps(fact, allow_nan=False)}]
        return answer

    def submit_answer(self, answer):
        response = super().submit_answer(answer)
        result = response.get("result")
        if result is None or result["accepted"]:
            return response
        del response["result"]
        return {"refused": "submission failed structure or provenance checks", "checks": result["checks"], **response}
