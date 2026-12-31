"""Write docs/config-reference.md from the settings models.

Run from the repository root: ``uv run python -m scripts.gen_config_reference``.
A test fails while the committed file is out of date.
"""

from backend.config_admin.reference import REFERENCE_PATH, generate


def main() -> None:
    REFERENCE_PATH.write_text(generate(), encoding="utf-8", newline="\n")
    print(f"wrote {REFERENCE_PATH}")


if __name__ == "__main__":
    main()
