import os
from urllib.parse import urlparse
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    amp_url: str
    amp_service_user: str
    amp_service_password: str
    curseforge_api_key: str
    data_dir: str
    rcon_host: str = ""  # where the instances' ASA RCON ports listen; default: the AMP_URL host (single-host ADS)

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        e = os.environ if env is None else env
        return cls(
            amp_url=e.get("AMP_URL", "").rstrip("/"),
            amp_service_user=e.get("AMP_SERVICE_USER", ""),
            amp_service_password=e.get("AMP_SERVICE_PASSWORD", ""),
            curseforge_api_key=e.get("CURSEFORGE_API_KEY", ""),
            data_dir=e.get("COMPANION_DATA_DIR", "/mnt/storage/ark-companion"),
            rcon_host=e.get("RCON_HOST") or urlparse(e.get("AMP_URL", "")).hostname or "",
        )

    def missing(self) -> list[str]:
        """Povinné proměnné prostředí, které chybí."""
        return [env for env, v in (("AMP_URL", self.amp_url), ("AMP_SERVICE_USER", self.amp_service_user),
                                   ("AMP_SERVICE_PASSWORD", self.amp_service_password),
                                   ("CURSEFORGE_API_KEY", self.curseforge_api_key)) if not v]
