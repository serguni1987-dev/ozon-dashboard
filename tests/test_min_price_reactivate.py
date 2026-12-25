from unitka import min_price_timer as timer


class Client:
    def _post(self, path, payload):
        if path.endswith("timer/update"):
            return {}
        return {"statuses": [
            {"product_id": 1, "expired_at": "2027-01-24T10:00:00Z", "min_price_for_auto_actions_enabled": True},
            {"product_id": 2, "expired_at": "", "min_price_for_auto_actions_enabled": False}]}


def test_reactivate_reports_offers_still_inactive(tmp_path):
    problems = timer._reactivate(Client(), [("A", 1, ""), ("B", 2, "")], tmp_path, pause=0)
    assert problems == ["B"]
    assert list((tmp_path / "logs").glob("min_price_reactivate_*.json"))
