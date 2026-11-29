"""Konfiguration aus Umgebungsvariablen (Zwölf-Faktoren-Prinzip)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_MIN_SECRET_LENGTH = 16


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    database_url: str

    llm_base_url: str
    llm_api_key: SecretStr
    llm_model: str = "tutor"
    llm_translation_model: str = "tutor-translate"  # eigener Alias im Gateway (ADR-2)
    llm_grading_model: str = "tutor-grade"  # Bewertung im Satztrainer (ADR-10)
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2

    api_token: SecretStr
    # Origins, die das Backend aus dem Browser aufrufen dürfen (Allowlist, nie "*").
    # Format in der Umgebung als JSON-Liste: CORS_ORIGINS='["http://localhost:5173"]'
    cors_origins: list[str] = []
    default_user_id: str = "default"

    max_turns_per_session: int = 60
    history_window: int = 20

    # Satztrainer: Größe einer Runde, Kostenschutz und Grenzen pro Aufgabe
    drill_round_size: int = Field(default=8, ge=1, le=12)
    drill_rounds_per_hour: int = Field(default=20, ge=1)
    drill_max_attempts: int = Field(default=3, ge=1)
    drill_recent_sentences: int = Field(default=30, ge=0)  # gegen Wiederholungen beim Erzeugen
    # Adaptive Runden (ADR-14 bis 16)
    drill_max_review_share: float = Field(default=0.5, ge=0, le=1)  # Anteil Wiederholungen
    drill_desired_retention: float = Field(default=0.9, gt=0.5, lt=1)  # Ziel von FSRS
    drill_fsrs_fuzzing: bool = True  # streut Abstände leicht, damit Karten nicht verklumpen
    drill_mastery_window_days: int = Field(default=60, ge=1)  # Zeitraum für die Beherrschung

    @field_validator("api_token")
    @classmethod
    def _api_token_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < _MIN_SECRET_LENGTH:
            raise ValueError(f"API_TOKEN muss mindestens {_MIN_SECRET_LENGTH} Zeichen haben")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # Pflichtfelder kommen aus der Umgebung
