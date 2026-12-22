import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    amp_url: str
    amp_service_user: str
    amp_service_password: str
    curseforge_api_key: str
    data_dir: str

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        e = os.environ if env is None else env
        return cls(
            amp_url=e.get("AMP_URL", "").rstrip("/"),
            amp_service_user=e.get("AMP_SERVICE_USER", ""),
            amp_service_password=e.get("AMP_SERVICE_PASSWORD", ""),
            curseforge_api_key=e.get("CURSEFORGE_API_KEY", ""),
            data_dir=e.get("COMPANION_DATA_DIR", "/mnt/storage/ark-companion"),
        )
