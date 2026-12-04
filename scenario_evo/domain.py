from dataclasses import asdict, dataclass, fields, replace
import math


@dataclass(frozen=True)
class Scenario:
    speed: float = 15.0
    gap: float = 16.0
    lead_brake_at: float = 1.5
    lead_decel: float = 6.0
    ego_reaction: float = 1.2
    ego_decel: float = 4.5
    horizon: float = 10.0
    dt: float = 0.05
    lead_brakes: bool = True

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("场景字段必须与 Scenario schema 完全一致")
        obj = cls(**data)
        obj.validate()
        return obj

    def validate(self):
        bounds = {"speed": (5, 22), "gap": (8, 40), "lead_brake_at": (1, 3),
                  "lead_decel": (3, 8), "ego_reaction": (0.2, 2),
                  "ego_decel": (3, 8), "horizon": (8, 12), "dt": (0.05, 0.05)}
        for name, (low, high) in bounds.items():
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"{name} 必须是 [{low}, {high}] 内的有限数值")
        if type(self.lead_brakes) is not bool:
            raise ValueError("lead_brakes 必须是 bool")
        if self.horizon < self.lead_brake_at + self.ego_reaction + self.speed / self.ego_decel + 1:
            raise ValueError("horizon 太短，无法完整观察制动过程")

    def to_dict(self):
        return asdict(self)


INTERVENTIONS = {
    "remove_lead_brake": {"lead_brakes": False},
    "shorten_ego_reaction": {"ego_reaction": 0.2},
}


def intervene(scenario, name):
    if name not in INTERVENTIONS:
        raise ValueError(f"不支持的干预 {name}")
    result = replace(scenario, **INTERVENTIONS[name])
    result.validate()
    return result


@dataclass
class Outcome:
    backend: str
    collision: bool
    collision_time_s: float | None
    min_gap_m: float
    min_ttc_s: float | None
    completed: bool
    wall_time_s: float
    trace: list
    metadata: dict

    def summary(self):
        return {k: v for k, v in asdict(self).items() if k != "trace"}
