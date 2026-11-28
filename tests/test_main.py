import os
from contextlib import ExitStack
from unittest.mock import Mock

import pytest

from app import main


@pytest.mark.parametrize("failure", [KeyboardInterrupt, RuntimeError])
def test_main_closes_both_sessions(config, monkeypatch, caplog, failure):
    deye, svitlobot = Mock(), Mock()
    monitor = Mock()
    monitor.run.side_effect = failure("credential-must-not-appear")
    monkeypatch.setattr(main, "load_config", lambda: config)
    monkeypatch.setattr(main, "setup_logging", Mock())
    monkeypatch.setattr(main, "lock_windows_instance", Mock())
    monkeypatch.setattr(main, "DeyeClient", Mock(return_value=deye))
    monkeypatch.setattr(main, "SvitlobotClient", Mock(return_value=svitlobot))
    monkeypatch.setattr(main, "GridMonitor", Mock(return_value=monitor))

    if failure is KeyboardInterrupt:
        main.main()
    else:
        with pytest.raises(SystemExit) as exit_info:
            main.main()
        assert exit_info.value.code == 1

    deye.close.assert_called_once()
    svitlobot.close.assert_called_once()
    assert "credential-must-not-appear" not in caplog.text


@pytest.mark.skipif(os.name != "nt", reason="Windows file locking")
def test_windows_instance_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "BASE_DIR", tmp_path)
    with ExitStack() as first:
        main.lock_windows_instance(first)
        with ExitStack() as second, pytest.raises(SystemExit):
            main.lock_windows_instance(second)

    with ExitStack() as third:
        main.lock_windows_instance(third)
