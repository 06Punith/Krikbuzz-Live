"""Deterministic demo match definition.

The demo match id is frozen as ``demo``. Teams and rosters are fictional but
realistic T20 line-ups: eleven players, a top-to-bottom batting order and six
bowling options per side.
"""

from __future__ import annotations

from dataclasses import dataclass

DEMO_MATCH_ID = "demo"
DEMO_MATCH_NAME = "Mumbai Mavericks vs Chennai Chargers"


@dataclass(frozen=True, slots=True)
class DemoPlayer:
    name: str
    role: str
    batting_order: int
    bowling_order: int | None = None


@dataclass(frozen=True, slots=True)
class DemoTeam:
    name: str
    short_name: str
    display_order: int
    players: tuple[DemoPlayer, ...]


DEMO_TEAMS: tuple[DemoTeam, ...] = (
    DemoTeam(
        name="Mumbai Mavericks",
        short_name="MUM",
        display_order=0,
        players=(
            DemoPlayer("Arjun Mehta", "batter", 1),
            DemoPlayer("Rohan Iyer", "batter", 2),
            DemoPlayer("Kabir Singh", "batter", 3),
            DemoPlayer("Dev Malhotra", "batter", 4),
            DemoPlayer("Ishaan Verma", "all_rounder", 5, bowling_order=5),
            DemoPlayer("Neel Kapoor", "wicketkeeper", 6),
            DemoPlayer("Yash Deshmukh", "all_rounder", 7, bowling_order=4),
            DemoPlayer("Aditya Rao", "bowler", 8, bowling_order=1),
            DemoPlayer("Karan Joshi", "bowler", 9, bowling_order=2),
            DemoPlayer("Vikram Nair", "bowler", 10, bowling_order=3),
            DemoPlayer("Sameer Khan", "bowler", 11, bowling_order=6),
        ),
    ),
    DemoTeam(
        name="Chennai Chargers",
        short_name="CHE",
        display_order=1,
        players=(
            DemoPlayer("Pranav Menon", "batter", 1),
            DemoPlayer("Aravind Suresh", "batter", 2),
            DemoPlayer("Siddharth Reddy", "batter", 3),
            DemoPlayer("Harish Pillai", "batter", 4),
            DemoPlayer("Naveen Kumar", "all_rounder", 5, bowling_order=5),
            DemoPlayer("Rahul Nambiar", "wicketkeeper", 6),
            DemoPlayer("Tejas Patil", "all_rounder", 7, bowling_order=4),
            DemoPlayer("Manoj Kulkarni", "bowler", 8, bowling_order=1),
            DemoPlayer("Suresh Babu", "bowler", 9, bowling_order=2),
            DemoPlayer("Ajay Deshpande", "bowler", 10, bowling_order=3),
            DemoPlayer("Ravi Chandran", "bowler", 11, bowling_order=6),
        ),
    ),
)
