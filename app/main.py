import logging
import os
from contextlib import ExitStack
from logging.handlers import RotatingFileHandler

from app.config import BASE_DIR, Config, load_config
from app.deye_client import DeyeClient
from app.svitlobot_client import SvitlobotClient
from app.monitor import GridMonitor


logger = logging.getLogger(__name__)


def lock_windows_instance(resources: ExitStack) -> None:
    if os.name != "nt":
        return

    import msvcrt

    lock_dir = BASE_DIR / "data"
    lock_dir.mkdir(exist_ok=True)
    lock_file = resources.enter_context((lock_dir / "monitor.lock").open("a+b"))
    lock_file.seek(0)
    try:
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        logger.error("Cannot acquire monitor lock. Check for another running instance.")
        raise SystemExit(1) from None


def setup_logging(log_level: str) -> None:
    logs_dir = BASE_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | "
        "%(name)s | %(message)s"
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        filename=logs_dir / "monitor.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )

    file_handler.setFormatter(formatter)

    logging.basicConfig(
        level=log_level,
        handlers=[
            console_handler,
            file_handler,
        ],
        force=True,
    )

    logging.getLogger("urllib3").setLevel(logging.WARNING)


def main() -> None:
    try:
        config = load_config()
    except ValueError as error:
        logger.error("Configuration error: %s", error)
        raise SystemExit(1) from None

    with ExitStack() as resources:
        lock_windows_instance(resources)
        setup_logging(config.log_level)

        logger.info("Deye-Svitlobot integration started")
        logger.info("DRY_RUN=%s", config.dry_run)
        logger.info("Poll interval: %s sec", config.poll_interval)
        logger.info("Ping interval: %s sec", config.ping_interval)
        logger.info("Max data age: %s sec", config.max_data_age)
        run_monitor(config, resources)


def run_monitor(config: Config, resources: ExitStack) -> None:
    try:
        deye_client = DeyeClient(config)
        resources.callback(deye_client.close)
        svitlobot_client = SvitlobotClient(config)
        resources.callback(svitlobot_client.close)
        monitor = GridMonitor(
            config=config,
            deye_client=deye_client,
            svitlobot_client=svitlobot_client,
        )

        monitor.run()

    except KeyboardInterrupt:
        logger.info("Monitoring stopped by user")

    except Exception as error:
        logger.error("Unexpected application error: %s", type(error).__name__)
        raise SystemExit(1) from None

    finally:
        logger.info("Application stopped")


if __name__ == "__main__":
    main()
