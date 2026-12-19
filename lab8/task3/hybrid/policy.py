from .config import Settings


def transition(tier: str, cfg: Settings) -> tuple[str, float] | None:
    if tier == "HOT":
        return "WARM", cfg.hot_seconds
    if tier == "WARM":
        return "COLD", cfg.cold_seconds
    return None


def target(tier: str, age_seconds: float, cfg: Settings) -> str:
    rule = transition(tier, cfg)
    return rule[0] if rule and age_seconds >= rule[1] else tier
