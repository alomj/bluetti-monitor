from dataclasses import dataclass

from .text import number

DRILLS = ("relaunch", "scan")


@dataclass(frozen=True)
class Launch:
    recovered: bool = False
    lost_since: float | None = None
    lost_alerted: bool = False
    drills: tuple = ()

    @classmethod
    def parse(cls, arguments):
        def value(name):
            return arguments[arguments.index(name) + 1] if name in arguments[:-1] else None

        return cls(
            recovered="--recovered" in arguments,
            lost_since=number(value("--lost-since")),
            lost_alerted="--lost-alerted" in arguments,
            drills=tuple(name for name in DRILLS if f"--test-{name}" in arguments),
        )

    def arguments(self):
        carried = ["--recovered"] if self.recovered else []
        if self.lost_since is not None:
            carried += ["--lost-since", f"{self.lost_since:.0f}"]
        if self.lost_alerted:
            carried.append("--lost-alerted")
        return carried
