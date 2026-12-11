"""
CLI entry point for the JungAI analysis pipeline.

Usage:
    python -m jungai.analyze <request.json> [--client anthropic|fake]

The request JSON must match jungai.schema.AnalysisRequest.
Reads ANTHROPIC_API_KEY from the environment (via get_client); never prints it.
Prints the AnalysisResult as indented JSON on stdout.
Exits with code 1 on input errors or analysis failure.

Example request.json:
    {
      "copy_text": "We help you rise to the challenge every single day ...",
      "whose_brand": "organization",
      "copy_type": "website"
    }
"""

import argparse
import json
import sys

from pydantic import ValidationError

from jungai.client import get_client
from jungai.pipeline import AnalysisFailed, analyze
from jungai.schema import AnalysisRequest


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m jungai.analyze",
        description="Score brand copy against 12 Jungian archetypes.",
    )
    parser.add_argument(
        "request_json",
        help="Path to a JSON file containing an AnalysisRequest.",
    )
    parser.add_argument(
        "--client",
        choices=["anthropic", "fake"],
        default=None,
        help=(
            "Client mode.  Overrides the JUNGAI_CLIENT environment variable. "
            "'anthropic' requires ANTHROPIC_API_KEY to be set."
        ),
    )
    args = parser.parse_args()

    # Load the request file.
    try:
        with open(args.request_json, encoding="utf-8") as fh:
            raw = json.load(fh)
    except OSError as exc:
        print(f"Cannot read {args.request_json}: {exc}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as exc:
        print(f"Invalid JSON in {args.request_json}: {exc}", file=sys.stderr)
        sys.exit(1)

    # Validate against the schema.
    try:
        request = AnalysisRequest.model_validate(raw)
    except ValidationError as exc:
        print(f"Invalid request: {exc}", file=sys.stderr)
        sys.exit(1)

    # Build the client (reads ANTHROPIC_API_KEY from env for "anthropic" mode).
    try:
        client = get_client(args.client)
    except (EnvironmentError, ValueError) as exc:
        print(f"Client error: {exc}", file=sys.stderr)
        sys.exit(1)

    # Run the pipeline.
    try:
        result = analyze(request, client)
    except AnalysisFailed as exc:
        print(f"Analysis failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # BudgetExceeded, AuthError, etc.
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    main()
