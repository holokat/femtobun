"""Canonical agent-written intent source and deterministic graph elaboration."""

from __future__ import annotations

from dataclasses import dataclass

from .model import (
    MAX_BUFFER_ITEMS,
    MAX_BYTE_BUFFER_BYTES,
    MAX_RANGE_END,
    BufferInput,
    ByteBufferInput,
    FbuError,
    Node,
    Program,
    SCHEMA_V0,
    SCHEMA_V1,
    SCHEMA_V2,
    SCHEMA_V3,
    ScalarInput,
)


INTENT_SCHEMA = "femtobun.intent/0"
INTENT_PRIMITIVES = ("checked_sum", "clf_summary", "sum_squares")
SUM_SOURCES = ("range", "values")
PARITIES = ("even", "odd")


@dataclass(frozen=True)
class Intent:
    primitive: str
    limit: int
    source: str | None = None
    parity: str | None = None

    def render(self) -> str:
        if self.primitive == "sum_squares":
            return f"sum_squares {self.source} {self.parity} {self.limit}"
        return f"{self.primitive} {self.limit}"


def _syntax(message: str, *, hint: str) -> FbuError:
    return FbuError("E_INTENT_SYNTAX", message, hint=hint)


def _canonical_tokens(source: str) -> list[str]:
    if not isinstance(source, str):
        raise _syntax("intent source must be text", hint="Supply one canonical intent line.")
    try:
        source.encode("ascii")
    except UnicodeEncodeError as error:
        raise _syntax(
            "intent source must contain ASCII only",
            hint="Use lowercase primitive words, spaces, and decimal digits.",
        ) from error
    line = source[:-1] if source.endswith("\n") else source
    if not line or "\n" in line or "\r" in line or "\t" in line:
        raise _syntax("intent source must be one line", hint="Remove extra lines and tabs.")
    if line.endswith(";"):
        line = line[:-1]
    if not line:
        raise _syntax("intent source is empty", hint="Supply one intent expression.")
    tokens = line.split(" ")
    if any(not token for token in tokens):
        raise _syntax("intent tokens require one space", hint="Use one space between tokens.")
    return tokens


def _natural(token: str, field: str) -> int:
    if not token.isdecimal() or (len(token) > 1 and token.startswith("0")):
        raise _syntax(
            f"{field} must be a canonical decimal integer",
            hint="Use decimal digits without a sign, separators, or leading zeroes.",
        )
    return int(token)


def parse_intent(source: str) -> Intent:
    """Parse the entire canonical intent grammar without implicit defaults."""

    tokens = _canonical_tokens(source)
    primitive = tokens[0]
    if primitive not in INTENT_PRIMITIVES:
        raise FbuError(
            "E_INTENT_PRIMITIVE",
            f"unknown intent primitive {primitive!r}",
            hint=f"Choose one of {list(INTENT_PRIMITIVES)}.",
        )
    if primitive in ("checked_sum", "clf_summary"):
        if len(tokens) != 2:
            raise _syntax(
                f"{primitive} requires one limit",
                hint=f"Use: {primitive} LIMIT",
            )
        limit = _natural(tokens[1], "limit")
        maximum = MAX_BUFFER_ITEMS if primitive == "checked_sum" else MAX_BYTE_BUFFER_BYTES
        if limit > maximum:
            raise FbuError(
                "E_INTENT_BOUND",
                f"{primitive} limit must be between 0 and {maximum}",
                hint=f"Choose a limit no greater than {maximum}.",
            )
        return Intent(primitive=primitive, limit=limit)

    if len(tokens) != 4:
        raise _syntax(
            "sum_squares requires a source, parity, and limit",
            hint="Use: sum_squares range|values even|odd LIMIT",
        )
    source_kind, parity = tokens[1:3]
    if source_kind not in SUM_SOURCES:
        raise FbuError(
            "E_INTENT_SOURCE",
            f"sum_squares source must be one of {list(SUM_SOURCES)}",
            hint="Use range for 0..n or values for a u64 buffer.",
        )
    if parity not in PARITIES:
        raise FbuError(
            "E_INTENT_PARITY",
            f"sum_squares parity must be one of {list(PARITIES)}",
            hint="Use even or odd.",
        )
    limit = _natural(tokens[3], "limit")
    maximum = MAX_RANGE_END if source_kind == "range" else MAX_BUFFER_ITEMS
    if limit > maximum:
        raise FbuError(
            "E_INTENT_BOUND",
            f"sum_squares {source_kind} limit must be between 0 and {maximum}",
            hint=f"Choose a limit no greater than {maximum}.",
        )
    return Intent(
        primitive=primitive,
        source=source_kind,
        parity=parity,
        limit=limit,
    )


def elaborate_intent(intent: Intent) -> Program:
    """Expand one intent into a complete verified Femtobun graph."""

    if not isinstance(intent, Intent):
        raise FbuError("E_INTENT_TYPE", "intent must be a parsed Intent value")
    if intent != parse_intent(intent.render()):
        raise FbuError("E_INTENT_VALUE", "intent value is not canonical")

    if intent.primitive == "checked_sum":
        program = Program(
            "checked_sum",
            BufferInput(1, "values", intent.limit),
            (
                Node(10, "elements", (1,), {}),
                Node(20, "checked_sum", (10,), {}),
            ),
            20,
            SCHEMA_V3,
        )
    elif intent.primitive == "clf_summary":
        program = Program(
            "clf_summary",
            ByteBufferInput(1, "log", intent.limit),
            (
                Node(10, "clf_parse", (1,), {}),
                Node(20, "clf_reduce", (10,), {}),
            ),
            20,
            SCHEMA_V2,
        )
    else:
        parity_value = 0 if intent.parity == "even" else 1
        if intent.source == "range":
            program_input = ScalarInput(1, "n", 0, intent.limit)
            schema = SCHEMA_V0
            source_op = "range"
            program_id = f"sum_{intent.parity}_squares_below_n"
        else:
            program_input = BufferInput(1, "values", intent.limit)
            schema = SCHEMA_V1
            source_op = "elements"
            program_id = f"sum_{intent.parity}_squares_in_buffer"
        program = Program(
            program_id,
            program_input,
            (
                Node(10, source_op, (1,), {}),
                Node(20, "parity", (10,), {"value": parity_value}),
                Node(30, "square", (10,), {}),
                Node(40, "filter", (30, 20), {}),
                Node(50, "sum", (40,), {}),
            ),
            50,
            schema,
        )
    program.verify()
    return program


def compile_intent(source: str) -> Program:
    """Parse and elaborate canonical source in one checked operation."""

    return elaborate_intent(parse_intent(source))


def intent_for_program(program: Program) -> Intent:
    """Recover source only when the program is exactly intent-representable."""

    program.verify()
    if program.schema == SCHEMA_V3:
        candidate = Intent("checked_sum", program.input.maximum_items)
    elif program.schema == SCHEMA_V2:
        candidate = Intent("clf_summary", program.input.maximum_bytes)
    elif program.schema in (SCHEMA_V0, SCHEMA_V1):
        parity_node = next((node for node in program.nodes if node.op == "parity"), None)
        if parity_node is None:
            raise FbuError("E_INTENT_NOT_REPRESENTABLE", "program has no parity node")
        parity = "even" if parity_node.attrs.get("value") == 0 else "odd"
        if program.schema == SCHEMA_V0:
            candidate = Intent("sum_squares", program.input.maximum, "range", parity)
        else:
            candidate = Intent("sum_squares", program.input.maximum_items, "values", parity)
    else:  # pragma: no cover, guarded by program verification
        raise FbuError("E_INTENT_NOT_REPRESENTABLE", "unsupported program schema")
    if elaborate_intent(candidate) != program:
        raise FbuError(
            "E_INTENT_NOT_REPRESENTABLE",
            "program metadata or graph is not the canonical expansion of an intent",
        )
    return candidate
