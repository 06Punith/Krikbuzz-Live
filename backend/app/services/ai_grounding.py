"""Pure grounding, validation, intent detection and deterministic fallbacks.

No database or network access lives here. Every fallback sentence is built
only from the supplied facts, and provider output is rejected if it contains
numbers or capitalized names that are absent from those facts.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.models.ai import (
    MAX_COMMENTARY_LENGTH,
    MAX_SUMMARY_HIGHLIGHT_LENGTH,
    SUMMARY_HIGHLIGHT_COUNT,
)

ASK_REFUSAL = (
    "I can only answer questions about the live match score, batters, bowlers, "
    "overs and recent deliveries from the stored match facts."
)

ASK_INTENTS = (
    "score",
    "target",
    "wickets",
    "boundaries",
    "top_scorer",
    "player",
    "bowling",
    "last_over",
    "result",
)

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])")
_CAPITALIZED_RE = re.compile(r"\b[A-Z][A-Za-z0-9'\u2019.-]*\b")
_SQL_RE = re.compile(
    r"\b(?:select|insert|update|delete|drop|alter|truncate)\b[^.]{0,80}"
    r"\b(?:from|into|table|set|where|values)\b",
    re.IGNORECASE,
)

_NAME_KEYS = frozenset(
    {
        "name",
        "team",
        "teams",
        "batting_team",
        "bowling_team",
        "batter",
        "bowler",
        "non_striker",
        "dismissed_batter",
        "match_name",
        "short_name",
    }
)

# Capitalized cricket/grammar words allowed mid-sentence in generated prose.
_ALLOWED_CAPITALIZED = frozenset(
    {
        "a",
        "after",
        "an",
        "and",
        "as",
        "at",
        "ball",
        "balls",
        "batter",
        "batters",
        "batter's",
        "best",
        "boundary",
        "boundaries",
        "bowler",
        "bowlers",
        "bowling",
        "but",
        "by",
        "cricket",
        "current",
        "dot",
        "economy",
        "extra",
        "extras",
        "final",
        "for",
        "four",
        "fours",
        "from",
        "he",
        "her",
        "his",
        "however",
        "in",
        "innings",
        "it",
        "its",
        "last",
        "latest",
        "maiden",
        "match",
        "meanwhile",
        "new",
        "next",
        "no",
        "non-striker",
        "not",
        "odi",
        "of",
        "on",
        "or",
        "over",
        "overs",
        "powerplay",
        "rate",
        "required",
        "result",
        "run",
        "runs",
        "she",
        "six",
        "sixes",
        "strike",
        "striker",
        "t20",
        "target",
        "team",
        "teams",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "total",
        "was",
        "were",
        "wicket",
        "wickets",
        "wide",
        "with",
    }
)

# Results that are merely labels/descriptions in the facts; names are checked
# only against the values under _NAME_KEYS.
_NO_NAME_KEYS = frozenset(
    {
        "extra_type",
        "wicket_type",
        "delivery_type",
        "status",
        "result_summary",
        "dismissal",
    }
)


class GroundedValidationError(ValueError):
    """Provider output failed grounding/length/safety validation."""


def _normalize_number(token: str) -> Decimal | None:
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


def collect_allowed_numbers(facts: Any) -> set[Decimal]:
    allowed: set[Decimal] = set()

    def walk(value: Any) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, int):
            allowed.add(Decimal(value))
            return
        if isinstance(value, float):
            if value == value and value not in (float("inf"), float("-inf")):
                allowed.add(Decimal(str(value)))
            return
        if isinstance(value, str):
            for token in _NUMBER_RE.findall(value):
                parsed = _normalize_number(token)
                if parsed is not None:
                    allowed.add(parsed)
            return
        if isinstance(value, dict):
            for child in value.values():
                walk(child)
            return
        if isinstance(value, list | tuple):
            for child in value:
                walk(child)

    walk(facts)
    return allowed


def collect_allowed_name_tokens(facts: Any) -> set[str]:
    tokens: set[str] = set()

    def add_name(value: str) -> None:
        for part in re.findall(r"[A-Za-z0-9'\u2019.-]+", value):
            cleaned = part.strip(".'\u2019-")
            if cleaned:
                tokens.add(cleaned.lower())

    def walk(value: Any, key: str | None = None) -> None:
        if key in _NAME_KEYS:
            if isinstance(value, str):
                add_name(value)
            elif isinstance(value, list | tuple):
                for item in value:
                    if isinstance(item, str):
                        add_name(item)
            return
        if isinstance(value, dict):
            for child_key, child in value.items():
                walk(child, child_key)
        elif isinstance(value, list | tuple):
            for child in value:
                walk(child, key)

    walk(facts)
    return tokens


def _validate_names(text: str, allowed_tokens: set[str]) -> None:
    for match in _CAPITALIZED_RE.finditer(text):
        token = match.group(0).strip(".'\u2019-")
        if not token:
            continue
        lowered = token.lower()
        prefix = text[: match.start()].rstrip()
        sentence_initial = not prefix or prefix[-1] in ".!?:\n"
        if sentence_initial:
            continue
        if lowered in _ALLOWED_CAPITALIZED or lowered in allowed_tokens:
            continue
        raise GroundedValidationError(
            "AI output mentioned a name that was not present in the facts."
        )


def clean_grounded_text(
    raw: object,
    facts: dict[str, Any],
    *,
    max_length: int,
    allowed_numbers: set[Decimal] | None = None,
    allowed_names: set[str] | None = None,
) -> str:
    if not isinstance(raw, str):
        raise GroundedValidationError("AI output must be a string.")
    if any(ord(char) < 32 and char not in "\n\r\t" for char in raw):
        raise GroundedValidationError("AI output contained control characters.")
    text = " ".join(raw.split()).strip()
    if not text:
        raise GroundedValidationError("AI output was empty.")
    if len(text) > max_length:
        raise GroundedValidationError("AI output was too long.")
    if any(marker in text for marker in ("<", ">", "`")):
        raise GroundedValidationError("AI output contained markup characters.")
    lowered = text.lower()
    if "http://" in lowered or "https://" in lowered or "www." in lowered:
        raise GroundedValidationError("AI output contained a URL.")
    if "javascript:" in lowered or "data:text/html" in lowered:
        raise GroundedValidationError("AI output contained a script URL.")
    if _SQL_RE.search(text):
        raise GroundedValidationError("AI output contained SQL-like content.")

    if allowed_numbers is None:
        allowed_numbers = collect_allowed_numbers(facts)
    for token in _NUMBER_RE.findall(text):
        parsed = _normalize_number(token)
        if parsed is None or parsed not in allowed_numbers:
            raise GroundedValidationError(
                "AI output contained a number that was not in the facts."
            )
    if allowed_names is None:
        allowed_names = collect_allowed_name_tokens(facts)
    _validate_names(text, allowed_names)
    return text


def validate_commentary_text(raw: object, facts: dict[str, Any]) -> str:
    return clean_grounded_text(
        raw,
        facts,
        max_length=MAX_COMMENTARY_LENGTH,
    )


def validate_summary_highlights(raw: object, facts: dict[str, Any]) -> list[str]:
    if not isinstance(raw, list) or len(raw) != SUMMARY_HIGHLIGHT_COUNT:
        raise GroundedValidationError(
            "Innings summary must contain exactly three highlights."
        )
    allowed_numbers = collect_allowed_numbers(facts)
    allowed_names = collect_allowed_name_tokens(facts)
    highlights = [
        clean_grounded_text(
            item,
            facts,
            max_length=MAX_SUMMARY_HIGHLIGHT_LENGTH,
            allowed_numbers=allowed_numbers,
            allowed_names=allowed_names,
        )
        for item in raw
    ]
    if len(set(highlights)) != len(highlights):
        raise GroundedValidationError("Innings summary highlights must be distinct.")
    return highlights


def validate_ask_answer(raw: object, facts: dict[str, Any]) -> str:
    return clean_grounded_text(raw, facts, max_length=600)


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    if count == 1:
        return f"{count} {singular}"
    default_plural = f"{singular}es" if singular.endswith("x") else f"{singular}s"
    return f"{count} {plural or default_plural}"


def _scoreline(innings: dict[str, Any]) -> str:
    verb = "are" if innings.get("status") == "in_progress" else "finished"
    return (
        f"{innings['batting_team']} {verb} {innings['total_runs']}/"
        f"{innings['wickets']} after {innings['overs']} overs at "
        f"{innings['run_rate']} runs per over."
    )


def fallback_commentary(facts: dict[str, Any]) -> str:
    ball = facts["ball"]
    score = facts["score"]
    batter = ball["batter"]
    bowler = ball["bowler"]
    extra_type = ball.get("extra_type")
    if ball.get("is_wicket"):
        dismissed = ball.get("dismissed_batter") or batter
        wicket = str(ball.get("wicket_type") or "wicket").replace("_", " ")
        lead = f"Wicket! {bowler} dismisses {dismissed} ({wicket})."
    elif extra_type == "wide":
        lead = f"Wide from {bowler}, {_plural(int(ball['extra_runs']), 'extra run')}."
    elif extra_type == "no_ball":
        if int(ball["batter_runs"]) > 0:
            lead = f"No ball from {bowler}; {batter} scores {ball['batter_runs']}."
        else:
            lead = f"No ball from {bowler}."
    elif extra_type in ("bye", "leg_bye"):
        label = "bye" if extra_type == "bye" else "leg bye"
        lead = f"{_plural(int(ball['extra_runs']), label)} off {bowler}."
    elif int(ball["batter_runs"]) == 4:
        lead = f"Four! {batter} finds the boundary off {bowler}."
    elif int(ball["batter_runs"]) == 6:
        lead = f"Six! {batter} clears the ropes off {bowler}."
    elif int(ball["batter_runs"]) == 0:
        lead = f"Dot ball: {bowler} concedes nothing to {batter}."
    else:
        lead = (
            f"{batter} takes {_plural(int(ball['batter_runs']), 'run')} off {bowler}."
        )
    text = f"{lead} {_scoreline(score)}"
    if len(text) > MAX_COMMENTARY_LENGTH:
        text = text[: MAX_COMMENTARY_LENGTH - 3].rstrip() + "..."
    return text


def fallback_summary(facts: dict[str, Any]) -> list[str]:
    innings = facts["innings"]
    first = _scoreline(innings)
    top = facts.get("top_scorer")
    if top:
        second = (
            f"{top['name']} top-scored with {top['runs']} runs from "
            f"{top['balls_faced']} balls, hitting "
            f"{_plural(int(top['fours']), 'four')} and "
            f"{_plural(int(top['sixes']), 'six')}."
        )
    else:
        second = (
            f"{innings['batting_team']} hit "
            f"{_plural(int(innings['fours']), 'four')} and "
            f"{_plural(int(innings['sixes']), 'six')}."
        )
    best = facts.get("best_bowler")
    result = facts.get("result_summary")
    if innings.get("innings_number") == 2 and result:
        third = f"Match result: {result}."
    elif best:
        third = (
            f"{best['name']} took {_plural(int(best['wickets']), 'wicket')} "
            f"for {best['runs_conceded']} runs in {best['overs']} overs."
        )
    else:
        third = f"Extras contributed {facts['extras']['total']} runs."
    return [first, second, third]


def _fallback_player(player: dict[str, Any]) -> str:
    if player["role"] == "batter":
        status = "out" if player.get("is_out") else "not out"
        return (
            f"{player['name']} has {player['runs']} runs from "
            f"{player['balls_faced']} balls, including "
            f"{_plural(int(player['fours']), 'four')} and "
            f"{_plural(int(player['sixes']), 'six')} ({status})."
        )
    economy = player.get("economy")
    economy_text = f" at an economy of {economy}" if economy is not None else ""
    return (
        f"{player['name']} has {_plural(int(player['wickets']), 'wicket')} "
        f"for {player['runs_conceded']} runs in {player['overs']} overs"
        f"{economy_text}."
    )


def fallback_ask_answer(intent: str, facts: dict[str, Any]) -> str:
    if intent not in ASK_INTENTS:
        return ASK_REFUSAL
    innings = facts.get("innings")
    if not isinstance(innings, dict):
        return "There is no live match data yet."
    if intent == "score":
        answer = _scoreline(innings)
        if (
            innings.get("status") == "in_progress"
            and innings.get("runs_needed") is not None
        ):
            answer += (
                f" {innings['bowling_team']} need {innings['runs_needed']} "
                f"runs from {innings['balls_remaining']} balls."
            )
        return answer
    if intent == "target":
        if innings.get("target") is None:
            return (
                f"{innings['batting_team']} are {innings['total_runs']}/"
                f"{innings['wickets']} after {innings['overs']} overs; "
                "there is no target in this innings."
            )
        if innings.get("status") == "completed":
            return _scoreline(innings)
        return (
            f"{innings['bowling_team']} need {innings['runs_needed']} runs "
            f"from {innings['balls_remaining']} balls to reach a target of "
            f"{innings['target']}. {innings['batting_team']} are "
            f"{innings['total_runs']}/{innings['wickets']} after "
            f"{innings['overs']} overs."
        )
    if intent == "wickets":
        return (
            f"{innings['bowling_team']} have taken "
            f"{_plural(int(innings['wickets']), 'wicket')}; "
            f"{innings['batting_team']} are {innings['total_runs']}/"
            f"{innings['wickets']} after {innings['overs']} overs."
        )
    if intent == "boundaries":
        boundaries = facts["boundaries"]
        return (
            f"{innings['batting_team']} have hit "
            f"{_plural(int(boundaries['fours']), 'four')} and "
            f"{_plural(int(boundaries['sixes']), 'six')} in {innings['overs']} overs."
        )
    if intent == "top_scorer":
        top = facts.get("top_scorer")
        if not top:
            return "No batter has scored runs yet."
        return (
            f"{top['name']} is the top scorer with {top['runs']} runs from "
            f"{top['balls_faced']} balls, including "
            f"{_plural(int(top['fours']), 'four')} and "
            f"{_plural(int(top['sixes']), 'six')}."
        )
    if intent == "player":
        player = facts.get("player")
        if not isinstance(player, dict):
            return "That player has no recorded match data yet."
        return _fallback_player(player)
    if intent == "bowling":
        best = facts.get("best_bowler")
        if not best:
            return f"{innings['bowling_team']} have no completed bowling figures yet."
        return (
            f"{best['name']} leads the bowling with "
            f"{_plural(int(best['wickets']), 'wicket')} for "
            f"{best['runs_conceded']} runs in {best['overs']} overs."
        )
    if intent == "last_over":
        last = facts.get("last_over")
        if not last:
            return "No deliveries have been bowled yet."
        parts = [
            f"Over {last['over_number']} produced {last['runs']} runs and "
            f"{_plural(int(last['wickets']), 'wicket')}."
        ]
        for delivery in last.get("deliveries", [])[-6:]:
            if delivery.get("is_wicket"):
                parts.append(f"{delivery['bowler']} dismissed {delivery['batter']}.")
            elif delivery.get("extra_type") in ("wide", "no_ball"):
                parts.append(
                    f"{delivery['bowler']} bowled a "
                    f"{str(delivery['extra_type']).replace('_', ' ')} for "
                    f"{delivery['total_runs']} run(s)."
                )
            elif delivery.get("batter_runs") == 4:
                parts.append(f"{delivery['batter']} hit a four.")
            elif delivery.get("batter_runs") == 6:
                parts.append(f"{delivery['batter']} hit a six.")
            elif delivery.get("total_runs") == 0:
                parts.append(f"{delivery['batter']} played a dot ball.")
            else:
                parts.append(
                    f"{delivery['batter']} scored "
                    f"{delivery['total_runs']} off {delivery['bowler']}."
                )
        return " ".join(parts)
    if intent == "result":
        result = facts.get("result_summary")
        if result:
            return f"Result: {result}."
        return f"The match is still live: {_scoreline(innings)}"
    return ASK_REFUSAL


def detect_ask_intent(
    question: str, player_names: list[str] | None = None
) -> str | None:
    lowered = " ".join(question.lower().split())
    for name in sorted(player_names or [], key=len, reverse=True):
        cleaned = " ".join(name.lower().split())
        if len(cleaned) >= 4 and cleaned in lowered:
            return "player"

    if any(
        phrase in lowered
        for phrase in (
            "result",
            "who won",
            "who is winning",
            "who's winning",
            "winning",
            "final summary",
            "match summary",
        )
    ):
        return "result"
    if any(
        phrase in lowered
        for phrase in (
            "last over",
            "previous over",
            "recent deliveries",
            "last few balls",
            "latest over",
        )
    ):
        return "last_over"
    if any(
        phrase in lowered
        for phrase in ("boundary", "boundaries", "four", "fours", "six", "sixes")
    ):
        return "boundaries"
    if any(
        phrase in lowered
        for phrase in (
            "top scorer",
            "top-scorer",
            "highest scorer",
            "highest score",
            "most runs",
            "leading run",
            "best batter",
            "top bat",
        )
    ):
        return "top_scorer"
    if any(
        phrase in lowered
        for phrase in ("required rate", "asking rate", "runs needed", "need to win")
    ):
        return "target"
    if any(phrase in lowered for phrase in ("target", "chase", "chasing")):
        return "target"
    if any(phrase in lowered for phrase in ("bowler", "bowling", "economy", "spell")):
        return "bowling"
    if any(
        phrase in lowered
        for phrase in ("wicket", "wickets", "dismissal", "dismissed", " out ")
    ):
        return "wickets"
    if any(
        phrase in lowered
        for phrase in (
            "score",
            "total",
            "how many runs",
            "current",
            "match situation",
            "status",
            "what happened",
            "how many overs",
            "run rate",
            "overs",
            "ball remaining",
            "balls remaining",
        )
    ):
        return "score"
    return None


def find_player_in_question(question: str, player_names: list[str]) -> str | None:
    lowered = " ".join(question.lower().split())
    for name in sorted(player_names, key=len, reverse=True):
        cleaned = " ".join(name.lower().split())
        if len(cleaned) >= 4 and cleaned in lowered:
            return name
    return None
