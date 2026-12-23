"""GlassBox interactive web demo dashboard (stdlib http.server, no heavy deps)."""

from .server import DEMO_LABEL, DISCLAIMER, DemoServer, build_challenge, run_custom_grade, run_round

__all__ = [
    "DEMO_LABEL",
    "DISCLAIMER",
    "DemoServer",
    "build_challenge",
    "run_custom_grade",
    "run_round",
]
