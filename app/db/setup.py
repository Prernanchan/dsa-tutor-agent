"""Create the tables and load the 28-day plan.

Run from the project root:  python -m app.db.setup
"""

from app.db.curriculum import seed_curriculum
from app.db.database import db_path, init_db, session


def main() -> None:
    with session() as conn:
        init_db(conn)
        count = seed_curriculum(conn)
    print(f"Database ready at {db_path()} with {count} curriculum days.")


if __name__ == "__main__":
    main()
