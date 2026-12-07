import json
import logging
import re
from pathlib import Path
from uuid import UUID

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"
PAIRS_WELL_WITH = "pairs well with:"


def load_prompt(name: str) -> str:
    prompt_path = PROMPTS_DIR / f"{name}.txt"
    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    return prompt_path.read_text().strip()


# Text that only decodes to lists nested deeper than this is junk, not an item number. Python's
# own JSON limit used to stop such text (RecursionError), but newer Pythons decode thousands of
# levels, so the limit is set here and the result no longer depends on the Python version.
_MAX_JSON_NESTING = 64


def _nesting(value: object) -> int:
    depth = 0
    while isinstance(value, list) and value:
        depth += 1
        if depth > _MAX_JSON_NESTING:
            break
        value = value[0]
    return depth


def _json(value: object) -> object:
    while isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (ValueError, RecursionError):
            return value
        if _nesting(decoded) > _MAX_JSON_NESTING:
            return value
        value = decoded
    return value


def _decoded(value: object) -> object:
    value = _json(value)
    while isinstance(value, list) and len(value) == 1:
        value = _json(value[0])
    return value


# Prompts label items as "[12] description", and some models echo the label (or the whole line)
# back as [12], "[12]" or "[12] description". The partner labels a line lists are not picks.
def _numbers_named(text: str) -> list[str]:
    if re.fullmatch(r"[\d\s,]*", text):
        return re.findall(r"\d+", text)
    text = re.sub(rf"{re.escape(PAIRS_WELL_WITH)}(\s*\[\s*\d+\s*\]\s*,?)+", "", text)
    if not re.match(r"\s*\[\s*\d+\s*\]", text):
        return []
    return re.findall(r"\[\s*(\d+)\s*\]", text)


def _item_number(value: object) -> int | None:
    value = _decoded(value)
    if isinstance(value, str):
        named = _numbers_named(value)
        value = named[0] if len(named) == 1 else value
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return None


def _names_several_items(entry: object) -> bool:
    if isinstance(entry, list):
        return len(entry) > 1
    return isinstance(entry, str) and len(_numbers_named(entry)) > 1


# An entry naming several items is a separate look or a run-on line, so no outfit is built from
# the answer; a prose answer is not read either, because one line would leave the rest behind.
def _entries(numbers: object) -> list[object] | None:
    numbers = _json(numbers)
    if isinstance(numbers, int | float):
        numbers = [numbers]
    if not isinstance(numbers, list):
        return None
    if len(numbers) == 1 and isinstance(inner := _decoded(numbers[0]), list):
        numbers = inner
    entries = [_decoded(entry) for entry in numbers]
    if any(_names_several_items(entry) for entry in entries):
        return None
    return entries


def picked_item_ids(numbers: object, number_map: dict[int, UUID]) -> list[UUID]:
    entries = _entries(numbers)
    if entries is None:
        logger.warning(f"AI returned items that are not one list of item numbers: {numbers!r}")
        entries = []
    picked: list[UUID] = []
    for num in entries:
        num_int = _item_number(num)
        if num_int is None:
            logger.warning(f"AI returned non-numeric item: {num}")
        elif num_int not in number_map:
            logger.warning(f"AI selected invalid item number: {num}")
        elif number_map[num_int] not in picked:
            picked.append(number_map[num_int])
    return picked


def json_object_from(content: str | None) -> dict | None:
    """The JSON object in an AI answer, also when it is fenced or has text around it."""
    text = (content or "").strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None
