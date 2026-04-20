from __future__ import annotations

from backend.app.runtime import get_runtime


def main() -> None:
    runtime = get_runtime()
    runtime.database.seed_demo_data(force=True)
    print("Demo business data has been seeded.")


if __name__ == "__main__":
    main()
