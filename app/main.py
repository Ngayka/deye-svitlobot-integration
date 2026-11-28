import logging
from logging.handlers import RotatingFileHandler

from app.config import BASE_DIR, load_config
from app.deye_client import DeyeClient
from app.svitlobot_client import SvitlobotClient
from app.monitor import GridMonitor


logger = logging.getLogger(__name__)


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
    config = load_config()

    setup_logging(config.log_level)

    logger.info("Deye-Svitlobot integration started")
    logger.info("DRY_RUN=%s", config.dry_run)
    logger.info("Poll interval: %s sec", config.poll_interval)
    logger.info("Ping interval: %s sec", config.ping_interval)
    logger.info("Max data age: %s sec", config.max_data_age)

    deye_client = DeyeClient(config)
    svitlobot_client = SvitlobotClient(config)

    try:
        monitor = GridMonitor(
            config=config,
            deye_client=deye_client,
            svitlobot_client=svitlobot_client,
        )

        monitor.run()

    except KeyboardInterrupt:
        logger.info("Monitoring stopped by user")

    except Exception:
        logger.exception("Unexpected application error")
        raise

    finally:
        deye_client.close()
        svitlobot_client.close()

        logger.info("Application stopped")


if __name__ == "__main__":
    main()