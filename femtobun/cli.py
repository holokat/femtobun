"""Command-line interface for agents and build systems."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

from .agent import dependency_slice, prepare_transaction, semantic_diff, usage_slice
from .capabilities import capability_manifest
from .capsule import apply_edit_capsule, compact_agent_view, create_edit_capsule
from .checked_sum import CheckedSum
from .clf import ClfSummary
from .codec import content_hash, decode, encode
from .history import append_history, history_summaries, read_history, restore_program, transaction_record
from .intent import compile_intent, intent_for_program
from .lower import analyze, emit_c, interpret
from .model import ByteBufferInput, FbuError, program_from_dict


class AgentArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise FbuError("E_ARGUMENT", message)


def _json_value(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FbuError("E_JSON", f"cannot read JSON from {path}: {error}") from error


def _json_file(path: Path) -> Dict[str, Any]:
    raw = _json_value(path)
    if not isinstance(raw, dict):
        raise FbuError("E_JSON", f"{path} must contain a JSON object")
    return raw


def _module(path: Path):
    try:
        return decode(path.read_bytes())
    except OSError as error:
        raise FbuError("E_IO", f"cannot read {path}: {error}") from error


def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise FbuError("E_IO", f"cannot write {path}: {error}") from error


def _atomic_write_text(path: Path, value: str) -> None:
    _atomic_write_bytes(path, value.encode("utf-8"))


def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve() == right.resolve()
    except OSError as error:
        raise FbuError("E_IO", f"cannot resolve output paths: {error}") from error


def build_parser() -> argparse.ArgumentParser:
    parser = AgentArgumentParser(prog="fbu", description="Femtobun v0.7 compiler and agent protocol")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("capabilities", help="describe the complete agent-facing interface")

    mesh = commands.add_parser("mesh", help="compile or restore lossless indexed mesh groups")
    mesh.add_argument("source", type=Path)
    mesh.add_argument("--target", choices=("analyze", "zlib", "lz4", "unpack"), default="analyze")
    mesh.add_argument("-o", "--output", type=Path)

    field = commands.add_parser("field", help="analyze or compile a 2D field graph")
    field.add_argument("source", type=Path)
    field.add_argument("--target", choices=("analyze", "c", "metal"), default="analyze")
    field.add_argument("--dense", action="store_true", help="disable repeat elimination")
    field.add_argument("-o", "--output", type=Path)

    scene = commands.add_parser("scene", help="analyze or compile a retained primitive scene")
    scene.add_argument("source", type=Path)
    scene.add_argument("--target", choices=("analyze", "c", "metal"), default="analyze")
    scene.add_argument("-o", "--output", type=Path)

    build = commands.add_parser("build", help="compile canonical intent source to a module")
    build.add_argument("source", type=Path)
    build.add_argument("output", type=Path)

    source = commands.add_parser("source", help="render a representable module as intent source")
    source.add_argument("module", type=Path)

    pack = commands.add_parser("pack", help="verify JSON and write canonical .fbu")
    pack.add_argument("source", type=Path)
    pack.add_argument("output", type=Path)

    unpack = commands.add_parser("unpack", help="render canonical .fbu as JSON")
    unpack.add_argument("module", type=Path)

    verify = commands.add_parser("verify", help="verify a canonical module")
    verify.add_argument("module", type=Path)

    inspect = commands.add_parser("inspect", help="inspect a module or dependency slice")
    inspect.add_argument("module", type=Path)
    inspect.add_argument("--node", type=int)

    query = commands.add_parser("query", help="inspect dependencies and consumers around one stable ID")
    query.add_argument("module", type=Path)
    query.add_argument("--node", type=int, required=True)
    query.add_argument(
        "--direction",
        choices=("dependencies", "consumers", "both"),
        default="both",
    )

    analysis = commands.add_parser("analyze", help="report static resources and selected lowering")
    analysis.add_argument("module", type=Path)
    analysis.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)

    lower = commands.add_parser("emit-c", help="emit C11-mode code using Clang/GCC extensions")
    lower.add_argument("module", type=Path)
    lower.add_argument("output", type=Path)
    lower.add_argument("--symbol", default="fbu_kernel")
    lower.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)

    compile_cmd = commands.add_parser("compile", help="compile a module to a native object")
    compile_cmd.add_argument("module", type=Path)
    compile_cmd.add_argument("output", type=Path)
    compile_cmd.add_argument("--symbol", default="fbu_kernel")
    compile_cmd.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)
    compile_cmd.add_argument("--clang", default="clang")
    compile_cmd.add_argument("--keep-c", type=Path)

    run = commands.add_parser("run", help="execute with the reference interpreter")
    run.add_argument("module", type=Path)
    run.add_argument("input", type=int)

    run_buffer = commands.add_parser("run-buffer", help="execute a buffer module with a JSON array")
    run_buffer.add_argument("module", type=Path)
    run_buffer.add_argument("input", type=Path)

    run_bytes = commands.add_parser("run-bytes", help="execute a byte-buffer module with a raw file")
    run_bytes.add_argument("module", type=Path)
    run_bytes.add_argument("input", type=Path)

    patch = commands.add_parser("apply", help="apply an atomic stable-ID patch")
    patch.add_argument("module", type=Path)
    patch.add_argument("patch", type=Path)
    patch.add_argument("output", type=Path, nargs="?")
    patch.add_argument("--dry-run", action="store_true", help="verify and preview without writing")
    patch.add_argument("--history", type=Path, help="append a reversible transaction receipt")

    capsule = commands.add_parser("capsule", help="bind one editable value to the current module")
    capsule.add_argument("module", type=Path)
    capsule.add_argument("--node", type=int, required=True)
    capsule.add_argument("--field", required=True)

    capsule_view = commands.add_parser("capsule-view", help="render the minimal model-facing view")
    capsule_view.add_argument("capsule", type=Path)
    capsule_view.add_argument("--request", required=True)

    apply_capsule = commands.add_parser(
        "apply-capsule",
        help="expand a one-value response into a checked transaction",
    )
    apply_capsule.add_argument("module", type=Path)
    apply_capsule.add_argument("capsule", type=Path)
    apply_capsule.add_argument("response", type=Path)
    apply_capsule.add_argument("output", type=Path, nargs="?")
    apply_capsule.add_argument("--dry-run", action="store_true", help="verify and preview without writing")
    apply_capsule.add_argument("--history", type=Path, help="append a reversible transaction receipt")

    history = commands.add_parser("history", help="list append-only transaction receipts")
    history.add_argument("log", type=Path)

    revert = commands.add_parser("revert", help="restore the checked base of one transaction")
    revert.add_argument("module", type=Path)
    revert.add_argument("log", type=Path)
    revert.add_argument("transaction_id")
    revert.add_argument("output", type=Path)

    diff = commands.add_parser("diff", help="produce a semantic stable-ID diff")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    return parser


def execute(args: argparse.Namespace) -> None:
    if args.command == "capabilities":
        _print(capability_manifest())
    elif args.command == "mesh":
        from .mesh_tool import process_mesh

        if args.target == "analyze":
            if args.output:
                raise FbuError("E_ARGUMENT", "analysis writes to stdout")
        elif not args.output or _same_path(args.source, args.output):
            raise FbuError("E_ARGUMENT", "choose a separate output file with -o")
        result = process_mesh(args.source, args.target, lambda data: _atomic_write_bytes(args.output, data))
        if args.output:
            result["output_path"] = str(args.output)
        _print(result)
    elif args.command == "field":
        from .field import MAX_TEXT, parse_field
        from .field_emit import emit_field_c, emit_field_metal

        with args.source.open("rb") as handle:
            raw = handle.read(MAX_TEXT + 1)
        graph = parse_field(raw.decode("latin1"), dense=args.dense)
        result = graph.report()
        if args.target == "analyze":
            if args.output is not None:
                raise FbuError("E_ARGUMENT", "analysis writes to stdout")
        else:
            if not args.output or _same_path(args.source, args.output):
                raise FbuError("E_ARGUMENT", "choose a separate output file with -o")
            emit = emit_field_c if args.target == "c" else emit_field_metal
            _atomic_write_text(args.output, emit(graph))
            result.update(target=args.target, output_path=str(args.output))
        _print(result)
    elif args.command == "scene":
        from .scene import MAX_TEXT, parse_scene
        from .scene_emit import emit_scene_c, emit_scene_metal

        with args.source.open("rb") as handle:
            raw = handle.read(MAX_TEXT + 1)
        scene = parse_scene(raw.decode("latin1"))
        result = scene.report()
        if args.target == "analyze":
            if args.output is not None:
                raise FbuError("E_ARGUMENT", "analysis writes to stdout")
        else:
            if not args.output or _same_path(args.source, args.output):
                raise FbuError("E_ARGUMENT", "choose a separate output file with -o")
            emit = emit_scene_c if args.target == "c" else emit_scene_metal
            _atomic_write_text(args.output, emit(scene))
            result.update(target=args.target, output_path=str(args.output))
        _print(result)
    elif args.command == "build":
        try:
            source = args.source.read_text(encoding="ascii")
        except (OSError, UnicodeDecodeError) as error:
            raise FbuError("E_IO", f"cannot read {args.source}: {error}") from error
        data = encode(compile_intent(source))
        _atomic_write_bytes(args.output, data)
        _print(
            {
                "ok": True,
                "source_bytes": len(source.encode("ascii")),
                "module_bytes": len(data),
                "output": str(args.output),
                "sha256": content_hash(data),
            }
        )
    elif args.command == "source":
        print(intent_for_program(_module(args.module)).render())
    elif args.command == "pack":
        program = program_from_dict(_json_file(args.source))
        data = encode(program)
        _atomic_write_bytes(args.output, data)
        _print({"ok": True, "bytes": len(data), "output": str(args.output), "sha256": content_hash(data)})
    elif args.command == "unpack":
        _print(_module(args.module).to_dict())
    elif args.command == "verify":
        program = _module(args.module)
        _print({"ok": True, "program_id": program.program_id, "sha256": content_hash(program)})
    elif args.command == "inspect":
        program = _module(args.module)
        _print(program.to_dict() if args.node is None else dependency_slice(program, args.node))
    elif args.command == "query":
        _print(usage_slice(_module(args.module), args.node, args.direction))
    elif args.command == "analyze":
        _print(analyze(_module(args.module), specialize=args.specialize))
    elif args.command == "emit-c":
        text = emit_c(_module(args.module), specialize=args.specialize, symbol=args.symbol)
        _atomic_write_text(args.output, text)
        _print({"ok": True, "bytes": len(text.encode("utf-8")), "output": str(args.output)})
    elif args.command == "compile":
        text = emit_c(_module(args.module), specialize=args.specialize, symbol=args.symbol)
        c_path = args.keep_c or args.output.with_suffix(".generated.c")
        _atomic_write_text(c_path, text)
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise FbuError("E_IO", f"cannot create output directory {args.output.parent}: {error}") from error
        command = [args.clang, "-std=c11", "-O3", "-DNDEBUG", "-c", str(c_path), "-o", str(args.output)]
        try:
            completed = subprocess.run(command, text=True, capture_output=True)
        except OSError as error:
            raise FbuError("E_BACKEND", f"cannot start Clang: {error}") from error
        if completed.returncode:
            raise FbuError("E_BACKEND", completed.stderr.strip() or "Clang failed")
        if args.keep_c is None:
            c_path.unlink()
        _print({"ok": True, "command": command, "output": str(args.output)})
    elif args.command == "run":
        program = _module(args.module)
        _print({"ok": True, "input": args.input, "result": interpret(program, args.input)})
    elif args.command == "run-buffer":
        values = _json_value(args.input)
        if not isinstance(values, list):
            raise FbuError("E_JSON", f"{args.input} must contain a JSON array")
        result = interpret(_module(args.module), values)
        if isinstance(result, CheckedSum):
            result = result.to_dict()
        _print({"ok": True, "input_items": len(values), "result": result})
    elif args.command == "run-bytes":
        program = _module(args.module)
        if not isinstance(program.input, ByteBufferInput):
            raise FbuError("E_INTERPRETER", "run-bytes requires a CLF summary module")
        try:
            input_size = args.input.stat().st_size
            if input_size > program.input.maximum_bytes:
                raise FbuError(
                    "E_PRECONDITION",
                    "byte buffer length is outside the declared bound",
                )
            with args.input.open("rb") as handle:
                values = handle.read(program.input.maximum_bytes + 1)
        except OSError as error:
            raise FbuError("E_IO", f"cannot read {args.input}: {error}") from error
        if len(values) > program.input.maximum_bytes:
            raise FbuError(
                "E_PRECONDITION",
                "byte buffer length is outside the declared bound",
            )
        result = interpret(program, values)
        if not isinstance(result, ClfSummary):  # pragma: no cover, guarded by input type
            raise FbuError("E_INTERPRETER", "run-bytes requires a CLF summary module")
        _print({"ok": True, "input_bytes": len(values), "result": result.to_dict()})
    elif args.command == "apply":
        program = _module(args.module)
        patch_document = _json_file(args.patch)
        result, preview = prepare_transaction(program, patch_document)
        if args.dry_run:
            _print({"ok": True, **preview})
            return
        if args.output is None:
            raise FbuError("E_ARGUMENT", "apply requires output unless --dry-run is set")
        if _same_path(args.output, args.patch):
            raise FbuError("E_ARGUMENT", "apply output must not overwrite its patch")
        if args.history is not None and any(
            _same_path(args.history, protected)
            for protected in (args.module, args.patch, args.output)
        ):
            raise FbuError(
                "E_ARGUMENT",
                "transaction history must use a path separate from the module, patch, and output",
            )
        data = encode(result)
        _atomic_write_bytes(args.output, data)
        response = {
            "ok": True,
            "output": str(args.output),
            "sha256": content_hash(data),
            "impact": preview["impact"],
        }
        if args.history is not None:
            record = transaction_record(
                program,
                result,
                patch_document,
                preview,
                output=str(args.output),
            )
            append_history(args.history, record)
            response["transaction_id"] = record["transaction_id"]
            response["history"] = str(args.history)
        _print(response)
    elif args.command == "capsule":
        _print(create_edit_capsule(_module(args.module), args.node, args.field))
    elif args.command == "capsule-view":
        _print(compact_agent_view(_json_file(args.capsule), args.request))
    elif args.command == "apply-capsule":
        program = _module(args.module)
        capsule_document = _json_file(args.capsule)
        response_document = _json_file(args.response)
        result, preview, patch_document = apply_edit_capsule(
            program,
            capsule_document,
            response_document,
        )
        if args.dry_run:
            _print({"ok": True, **preview, "expanded_patch": patch_document})
            return
        if args.output is None:
            raise FbuError("E_ARGUMENT", "apply-capsule requires output unless --dry-run is set")
        protected_paths = (args.module, args.capsule, args.response)
        if any(_same_path(args.output, protected) for protected in protected_paths):
            raise FbuError("E_ARGUMENT", "apply-capsule output must use a separate path")
        if args.history is not None and any(
            _same_path(args.history, protected)
            for protected in (*protected_paths, args.output)
        ):
            raise FbuError(
                "E_ARGUMENT",
                "transaction history must use a separate path",
            )
        data = encode(result)
        _atomic_write_bytes(args.output, data)
        command_response = {
            "ok": True,
            "output": str(args.output),
            "sha256": content_hash(data),
            "impact": preview["impact"],
        }
        if args.history is not None:
            record = transaction_record(
                program,
                result,
                patch_document,
                preview,
                output=str(args.output),
            )
            append_history(args.history, record)
            command_response["transaction_id"] = record["transaction_id"]
            command_response["history"] = str(args.history)
        _print(command_response)
    elif args.command == "history":
        records = read_history(args.log)
        _print({"ok": True, "history": str(args.log), "transactions": history_summaries(records)})
    elif args.command == "revert":
        if _same_path(args.output, args.log):
            raise FbuError("E_ARGUMENT", "revert output must not overwrite transaction history")
        restored = restore_program(_module(args.module), read_history(args.log), args.transaction_id)
        data = encode(restored)
        _atomic_write_bytes(args.output, data)
        _print({"ok": True, "output": str(args.output), "sha256": content_hash(data)})
    elif args.command == "diff":
        _print(semantic_diff(_module(args.before), _module(args.after)))
    else:  # pragma: no cover
        raise FbuError("E_COMMAND", f"unsupported command {args.command!r}")


def main(argv: list[str] | None = None) -> int:
    try:
        execute(build_parser().parse_args(argv))
        return 0
    except FbuError as error:
        print(json.dumps({"ok": False, "error": error.as_dict()}, sort_keys=True), file=sys.stderr)
        return 2
    except OSError as error:
        wrapped = FbuError("E_IO", str(error))
        print(json.dumps({"ok": False, "error": wrapped.as_dict()}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
