from dataclasses import dataclass


@dataclass(frozen=True)
class Snapshot:
    status: str = "starting"
    message: str = ""
    nearby: tuple = ()
    scanning: bool = False
    data: dict | None = None
    read_at: float | None = None
    grid: bool | None = None
    grid_since: float | None = None
    grid_since_exact: bool = False
    failures: int = 0
    samples: tuple = ()
