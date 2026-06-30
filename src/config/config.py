import logging
from logging import Logger
from pydantic_settings import BaseSettings, SettingsConfigDict
from pythonjsonlogger import jsonlogger


def get_logger(module_name: str = __name__) -> Logger:
    # Set up logger
    logger = logging.getLogger(module_name)
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(jsonlogger.JsonFormatter())
    logger.handlers.clear()
    logger.addHandler(handler)
    return logger


class Settings(BaseSettings):
    MIN_NUM_PG_DB_CONNECTIONS_PER_WORKER: int = 1
    MAX_NUM_PG_DB_CONNECTIONS_PER_WORKER: int = 5
    POSTGRES_HOST: str = ''
    POSTGRES_DB: str = ''
    POSTGRES_USER: str = ''
    POSTGRES_PASSWORD: str = ''
    POSTGRES_PORT: int = 5432

    GEOCODING_SERVICE_HOST: str = ''

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra='ignore'
    )


SETTINGS = Settings()
