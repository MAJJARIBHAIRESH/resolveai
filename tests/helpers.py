import ast
import re

import db
import seed


def make_world(tmp_path, per_scenario=1):
    con = db.connect(tmp_path / "t.db")
    cases = seed.build_world(con, per_scenario)
    return con, {c["scenario"]: c for c in cases}


def fake_llm(planner=None, intake_override=None, sanity=None):
    """Stand-in for llm.chat_json that dispatches on the system prompt."""
    from agent import classify_keywords

    def chat_json(system, user, max_tokens=300, case_id=None):
        if "classify customer refund tickets" in system:
            out = {"reason": classify_keywords(user), "legal_threat": False, "suspicious_instructions": False}
            out.update(intake_override or {})
            return out
        if "plan the investigation" in system:
            missing = ast.literal_eval(re.search(r"Missing: (\[.*?\])", user).group(1))
            if planner:
                return planner(missing)
            return {"tool": missing[0] if missing else "done", "query": "refund policy"}
        if "cautious reviewer" in system:
            return sanity or {"consistent": True, "concern": ""}
        return None
    return chat_json
