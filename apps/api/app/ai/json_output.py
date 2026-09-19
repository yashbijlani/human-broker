import json
import re
from typing import Any

from pydantic import BaseModel, ValidationError


class StructuredOutputError(ValueError):
    pass


def _candidate_json_strings(content: str) -> list[str]:
    stripped = content.strip()
    candidates = [stripped]
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", stripped, flags=re.IGNORECASE | re.DOTALL)
    candidates.extend(block.strip() for block in fenced)

    # Extract only balanced top-level JSON objects/arrays. This is deliberately
    # stricter than a greedy regex and ignores prose outside the JSON value.
    for start, character in enumerate(stripped):
        if character not in "[{":
            continue
        closing = "}" if character == "{" else "]"
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(stripped)):
            current = stripped[index]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current == character:
                depth += 1
            elif current == closing:
                depth -= 1
                if depth == 0:
                    candidates.append(stripped[start : index + 1])
                    break
    return candidates


def parse_and_validate_json(content: str, schema: type[BaseModel]) -> BaseModel:
    errors: list[str] = []
    for candidate in dict.fromkeys(_candidate_json_strings(content)):
        try:
            value: Any = json.loads(candidate)
            return schema.model_validate(value)
        except (json.JSONDecodeError, ValidationError) as exc:
            errors.append(str(exc))
    raise StructuredOutputError(
        f"Model output did not contain valid {schema.__name__} JSON"
        + (f": {errors[-1][:300]}" if errors else "")
    )
