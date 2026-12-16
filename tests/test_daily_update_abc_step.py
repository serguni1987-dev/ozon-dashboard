from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _text():
    return (ROOT / "app" / "daily_update.ps1").read_text(encoding="utf-8-sig")


def test_daily_update_publishes_abc_xyz_before_plan_and_pulse():
    text = _text()
    step = 'Invoke-PyRetry "unitka.calc_abc_xyz" @("--publish")'
    assert text.count(step) == 1
    abc = text.index(step)
    assert abc < text.index('Invoke-PyRetry "unitka.calc_action_plan"')
    assert abc < text.index('Invoke-PyRetry "unitka.calc_pulse"')


def test_daily_update_abc_step_failure_is_reported_not_fatal():
    text = _text()
    start = text.index('Invoke-PyRetry "unitka.calc_abc_xyz"')
    assert "пропущен после повторов" in text[start:start + 300]
