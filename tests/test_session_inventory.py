import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from session_inventory import InfraiSessionClient, LearnerSessionRequest, SessionInventory


def test_sign_out_other_devices_keeps_current_session_and_revokes_the_rest():
    calls = []

    def transport(request):
        calls.append((request.method, request.full_url, request.data))
        if request.method == "GET":
            return 200, {"ok": True, "data": {"sessions": [
                {"session_id": "session-web"},
                {"session_id": "session-phone"},
                {"session_id": "session-tablet"},
            ]}, "error": None, "metadata": {}}, {}
        return 200, {"ok": True, "data": {}, "error": None, "metadata": {}}, {}

    decision = SessionInventory(InfraiSessionClient("test-key", transport=transport)).sign_out_other_devices(
        LearnerSessionRequest("learner-42", "session-web")
    )

    assert decision.retained_session_id == "session-web"
    assert decision.revoked_session_ids == ("session-phone", "session-tablet")
    assert [call[0] for call in calls] == ["GET", "POST", "POST"]
    assert calls[1][1].endswith("/v1/auth/session/revoke/session-phone")
    assert calls[1][2] == b'{"session_id": "session-phone"}'
