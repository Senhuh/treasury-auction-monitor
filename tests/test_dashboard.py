from streamlit.testing.v1 import AppTest

from treasury_auctions import config


def test_dashboard_runs_on_the_sample_data(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    app = AppTest.from_file(str(config.ROOT / "app" / "dashboard.py"), default_timeout=60).run()
    assert not app.exception
    assert "sample data" in app.caption[0].value
    app.selectbox[0].select(30).run()
    assert not app.exception
